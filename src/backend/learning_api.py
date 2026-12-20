from pathlib import Path
from typing import Annotated, Callable

from fastapi import APIRouter, Depends, Query, Response

from .ai import (
    AIResponseError,
    Provider,
    analyze_topics,
    answer_question,
    conversational_reply,
    followup_history,
    generate_quiz,
    local_excerpt,
    rank_chunks,
)
from .contracts import AttemptCreate, ConversationCreate, ConversationUpdate, MessageCreate, QuizCreate, TopicPlan
from .documents import DocumentChunk, list_project_chunks
from .learning import Learning
from .projects import ValidationError, get_project
from .topic_terms import require_topic_mentions


def learning_router(db_path: str | Path, current_owner: Callable, provider: Provider) -> APIRouter:
    router = APIRouter(prefix="/projects/{project_id}")
    Owner = Annotated[int, Depends(current_owner)]

    def learning(project_id: int, owner_id: Owner) -> Learning:
        return Learning(db_path, get_project(db_path, project_id, owner_id=owner_id), owner_id)

    Study = Annotated[Learning, Depends(learning)]

    def material(study: Learning) -> list[DocumentChunk]:
        return list_project_chunks(db_path, study.project_id, owner_id=study.owner_id)

    def search(study: Learning, query: str, limit: int = 4) -> list[dict]:
        return rank_chunks(db_path, study.project_id, study.owner_id, material(study), query, provider, limit)

    @router.get("/search", tags=["Материалы"])
    def find(study: Study, q: Annotated[str, Query(min_length=1, max_length=4000)],
             limit: Annotated[int, Query(ge=1, le=5)] = 4) -> list[dict]:
        if not q.strip():
            raise ValidationError("Введите запрос для поиска.")
        return search(study, q.strip(), limit)

    @router.get("/conversations", tags=["Диалоги"])
    def conversations(study: Study) -> list[dict]:
        return study.list_conversations()

    @router.post("/conversations", status_code=201, tags=["Диалоги"])
    def start_conversation(study: Study, body: ConversationCreate) -> dict:
        return study.create_conversation(body.title)

    @router.get("/conversations/{conversation_id}", tags=["Диалоги"])
    def conversation(study: Study, conversation_id: str) -> dict:
        result = study.conversation(conversation_id)
        # Hide spurious citations in old small-talk exchanges without rewriting saved text.
        messages = result["messages"]
        for question, reply in zip(messages, messages[1:]):
            if (question["role"] == "user" and reply["status"] == "ok"
                    and conversational_reply(question["content"])):
                reply.update(status="conversation", sources=[])
        return result

    @router.patch("/conversations/{conversation_id}", tags=["Диалоги"])
    def rename_conversation(study: Study, conversation_id: str, body: ConversationUpdate) -> dict:
        return study.rename_conversation(conversation_id, body.title)

    @router.delete("/conversations/{conversation_id}", status_code=204, tags=["Диалоги"])
    def delete_conversation(study: Study, conversation_id: str) -> Response:
        study.delete_conversation(conversation_id)
        return Response(status_code=204)

    @router.post("/conversations/{conversation_id}/messages", status_code=201, tags=["Диалоги"])
    def send_message(study: Study, conversation_id: str, body: MessageCreate) -> dict:
        messages = study.conversation(conversation_id, recent=True)["messages"]
        previous_id = messages[-1]["id"] if messages else 0
        if body.local:
            reply = local_excerpt(body.content, material(study))
            return study.save_exchange(conversation_id, previous_id, body.content, reply)
        reply = conversational_reply(body.content)
        if reply is None:
            history = followup_history(body.content, messages)
            query = body.content if not history else f"{history[0]['content']}\n{body.content}"
            matches = search(study, query)
            reply = answer_question(provider, body.content, history, matches)
        return study.save_exchange(conversation_id, previous_id, body.content, reply)

    @router.get("/quizzes", tags=["Квизы"])
    def quizzes(study: Study) -> list[dict]:
        return study.list_quizzes()

    @router.post("/quizzes", status_code=201, tags=["Квизы"])
    def create_quiz(study: Study, body: QuizCreate) -> dict:
        chunks = material(study)
        require_topic_mentions(chunks, body.topic, body.num_questions)
        matches = rank_chunks(db_path, study.project_id, study.owner_id, chunks, body.topic, provider, 5)
        questions = generate_quiz(provider, body.topic, body.num_questions, matches, project=study.project)
        return study.create_quiz(body.topic, questions)

    @router.get("/quizzes/{quiz_id}", tags=["Квизы"])
    def quiz(study: Study, quiz_id: str) -> dict:
        return study.quiz(quiz_id)

    @router.delete("/quizzes/{quiz_id}", status_code=204, tags=["Квизы"])
    def delete_quiz(study: Study, quiz_id: str) -> Response:
        study.delete_quiz(quiz_id)
        return Response(status_code=204)

    @router.post("/quizzes/{quiz_id}/attempt", tags=["Квизы"])
    def submit(study: Study, quiz_id: str, body: AttemptCreate) -> dict:
        return study.submit(quiz_id, body.answers)

    @router.get("/quizzes/{quiz_id}/attempt", tags=["Квизы"])
    def attempt(study: Study, quiz_id: str) -> dict:
        return study.attempt(quiz_id)

    @router.get("/topics", tags=["Прогресс"])
    def topics(study: Study) -> list[dict]:
        return study.progress()["topics"]

    @router.put("/topics", tags=["Прогресс"])
    def set_topics(study: Study, body: TopicPlan) -> list[dict]:
        study.set_topics(body)
        return study.progress()["topics"]

    @router.post("/topics/analyze", tags=["Прогресс"])
    def analyze(study: Study) -> list[dict]:
        plan = analyze_topics(provider, material(study))
        try:
            study.set_topics(plan)
        except ValidationError as error:
            raise AIResponseError("Модель вернула некорректные зависимости между темами.") from error
        return study.progress()["topics"]

    @router.get("/progress", tags=["Прогресс"])
    def progress(study: Study) -> dict:
        return study.progress()

    return router
