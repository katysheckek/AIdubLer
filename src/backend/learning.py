import json
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from uuid import uuid4

from .contracts import TopicPlan
from .db import connect_db
from .projects import Project, ProjectNotFoundError, ValidationError


MASTERY_PERCENT = 80
REVIEW_AFTER = timedelta(days=7)


class LearningRecordNotFoundError(LookupError):
    pass


class LearningConflictError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _message(row) -> dict:
    return {**dict(row), "sources": json.loads(row["sources"])}


def _public_quiz(row) -> dict:
    questions = [
        {"id": item["id"], "text": item["text"], "options": item["options"],
         "multiple": len(item["correct_options"]) > 1}
        for item in json.loads(row["questions"])
    ]
    return {"id": row["id"], "topic": row["topic"], "created_at": row["created_at"],
            "questions": questions, "submitted": bool(row["submitted"])}


def _evaluate(quiz, answers: dict[int, list[int]]) -> list[dict]:
    questions = json.loads(quiz["questions"])
    if set(answers) != {item["id"] for item in questions}:
        raise ValidationError("Ответьте на все вопросы квиза.")
    feedback = []
    for item in questions:
        selected = answers[item["id"]]
        if len(set(selected)) != len(selected) or any(
            not 0 <= index < len(item["options"]) for index in selected
        ) or (len(item["correct_options"]) == 1 and len(selected) != 1):
            raise ValidationError(f"Недопустимый ответ на вопрос {item['id']}.")
        feedback.append({
            "question_id": item["id"],
            "selected_options": sorted(selected),
            "correct_options": sorted(item["correct_options"]),
            "is_correct": set(selected) == set(item["correct_options"]),
            "explanation": item["explanation"],
            "source": item["source"],
        })
    return feedback


def _result(quiz, attempt, feedback: list[dict]) -> dict:
    return {
        "id": attempt["id"],
        "quiz_id": quiz["id"],
        "topic": quiz["topic"],
        "correct_count": attempt["correct_count"],
        "question_count": attempt["question_count"],
        "percent": round(100 * attempt["correct_count"] / attempt["question_count"], 1),
        "created_at": attempt["created_at"],
        "feedback": feedback,
    }


class Learning:
    def __init__(self, db_path: str | Path, project: Project, owner_id: int) -> None:
        self.db_path = db_path
        self.project = project
        self.project_id = project.id
        self.owner_id = owner_id

    @contextmanager
    def _transaction(self, *, write: bool = False):
        with closing(connect_db(self.db_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if not connection.execute(
                "SELECT 1 FROM projects WHERE id = ? AND owner_id = ? AND created_at = ?",
                (self.project_id, self.owner_id, self.project.created_at),
            ).fetchone():
                raise ProjectNotFoundError(f"Проект с ID {self.project_id} не найден.")
            yield connection

    def _conversation(self, connection, conversation_id: str):
        row = connection.execute(
            "SELECT * FROM conversations WHERE project_id = ? AND id = ?",
            (self.project_id, conversation_id),
        ).fetchone()
        if not row:
            raise LearningRecordNotFoundError("Диалог не найден.")
        return row

    def create_conversation(self, title: str) -> dict:
        with self._transaction(write=True) as connection:
            row = connection.execute(
                "INSERT INTO conversations VALUES (?, ?, ?, ?) RETURNING *",
                (uuid4().hex, self.project_id, title, _now()),
            ).fetchone()
            return dict(row)

    def list_conversations(self) -> list[dict]:
        with self._transaction() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT * FROM conversations WHERE project_id = ? ORDER BY created_at DESC, id",
                (self.project_id,),
            )]

    def rename_conversation(self, conversation_id: str, title: str) -> dict:
        with self._transaction(write=True) as connection:
            self._conversation(connection, conversation_id)
            row = connection.execute(
                "UPDATE conversations SET title = ? WHERE id = ? RETURNING *",
                (title, conversation_id),
            ).fetchone()
            return dict(row)

    def delete_conversation(self, conversation_id: str) -> None:
        with self._transaction(write=True) as connection:
            self._conversation(connection, conversation_id)
            connection.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    def conversation(self, conversation_id: str, *, recent: bool = False) -> dict:
        with self._transaction() as connection:
            conversation = self._conversation(connection, conversation_id)
            rows = connection.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id DESC LIMIT ?",
                (conversation_id, 8 if recent else -1),
            ).fetchall()
            return {**dict(conversation), "messages": [_message(row) for row in reversed(rows)]}

    def save_exchange(self, conversation_id: str, previous_id: int, question: str, reply: dict) -> dict:
        with self._transaction(write=True) as connection:
            self._conversation(connection, conversation_id)
            latest = connection.execute(
                "SELECT coalesce(max(id), 0) FROM messages WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()[0]
            if latest != previous_id:
                raise LearningConflictError("Диалог уже обновился. Загрузите историю и повторите вопрос.")
            now = _now()
            user = connection.execute(
                """
                INSERT INTO messages(conversation_id, role, content, created_at)
                VALUES (?, 'user', ?, ?) RETURNING *
                """,
                (conversation_id, question, now),
            ).fetchone()
            assistant = connection.execute(
                """
                INSERT INTO messages(conversation_id, role, content, status, sources, created_at)
                VALUES (?, 'assistant', ?, ?, ?, ?) RETURNING *
                """,
                (conversation_id, reply["content"], reply["status"], json.dumps(reply["sources"]), now),
            ).fetchone()
            return {"user": _message(user), "assistant": _message(assistant)}

    def _quiz(self, connection, quiz_id: str):
        row = connection.execute(
            """
            SELECT quizzes.*, topics.name AS topic, attempts.id IS NOT NULL AS submitted
            FROM quizzes
            JOIN topics ON topics.id = quizzes.topic_id
            LEFT JOIN attempts ON attempts.quiz_id = quizzes.id
            WHERE quizzes.project_id = ? AND quizzes.id = ?
            """,
            (self.project_id, quiz_id),
        ).fetchone()
        if not row:
            raise LearningRecordNotFoundError("Квиз не найден.")
        return row

    def create_quiz(self, topic: str, questions: list[dict]) -> dict:
        with self._transaction(write=True) as connection:
            quiz_id = uuid4().hex
            connection.execute(
                "INSERT OR IGNORE INTO topics(project_id, name, name_key) VALUES (?, ?, ?)",
                (self.project_id, topic, topic.casefold()),
            )
            topic_id = connection.execute(
                "SELECT id FROM topics WHERE project_id = ? AND name_key = ?",
                (self.project_id, topic.casefold()),
            ).fetchone()["id"]
            connection.execute(
                "INSERT INTO quizzes VALUES (?, ?, ?, ?, ?)",
                (quiz_id, self.project_id, topic_id, json.dumps(questions), _now()),
            )
            return _public_quiz(self._quiz(connection, quiz_id))

    def quiz(self, quiz_id: str) -> dict:
        with self._transaction() as connection:
            return _public_quiz(self._quiz(connection, quiz_id))

    def list_quizzes(self) -> list[dict]:
        with self._transaction() as connection:
            return [dict(row) | {"submitted": bool(row["submitted"])} for row in connection.execute(
                """
                SELECT quizzes.id, topics.name AS topic, quizzes.created_at,
                       attempts.id IS NOT NULL AS submitted
                FROM quizzes
                JOIN topics ON topics.id = quizzes.topic_id
                LEFT JOIN attempts ON attempts.quiz_id = quizzes.id
                WHERE quizzes.project_id = ? ORDER BY quizzes.created_at DESC, quizzes.id
                """,
                (self.project_id,),
            )]

    def delete_quiz(self, quiz_id: str) -> None:
        with self._transaction(write=True) as connection:
            if self._quiz(connection, quiz_id)["submitted"]:
                raise LearningConflictError("Пройденный квиз входит в историю обучения.")
            connection.execute("DELETE FROM quizzes WHERE id = ?", (quiz_id,))

    def submit(self, quiz_id: str, answers: dict[int, list[int]]) -> dict:
        with self._transaction(write=True) as connection:
            quiz = self._quiz(connection, quiz_id)
            feedback = _evaluate(quiz, answers)
            stored = json.dumps({str(key): sorted(value) for key, value in answers.items()}, sort_keys=True)
            attempt = connection.execute(
                "SELECT * FROM attempts WHERE quiz_id = ?", (quiz_id,),
            ).fetchone()
            if attempt:
                if attempt["answers"] != stored:
                    raise LearningConflictError("Этот квиз уже пройден.")
                return _result(quiz, attempt, feedback)
            attempt = connection.execute(
                """
                INSERT INTO attempts(quiz_id, answers, correct_count, question_count, created_at)
                VALUES (?, ?, ?, ?, ?) RETURNING *
                """,
                (quiz_id, stored, sum(item["is_correct"] for item in feedback), len(feedback), _now()),
            ).fetchone()
            return _result(quiz, attempt, feedback)

    def attempt(self, quiz_id: str) -> dict:
        with self._transaction() as connection:
            quiz = self._quiz(connection, quiz_id)
            attempt = connection.execute(
                "SELECT * FROM attempts WHERE quiz_id = ?", (quiz_id,),
            ).fetchone()
            if not attempt:
                raise LearningRecordNotFoundError("Результат квиза не найден.")
            answers = {int(key): value for key, value in json.loads(attempt["answers"]).items()}
            return _result(quiz, attempt, _evaluate(quiz, answers))

    def set_topics(self, plan: TopicPlan) -> None:
        with self._transaction(write=True) as connection:
            graph = {
                row["name_key"]: json.loads(row["prerequisites"])
                for row in connection.execute(
                    "SELECT name_key, prerequisites FROM topics WHERE project_id = ?", (self.project_id,),
                )
            }
            updates = {
                topic.name.casefold(): list(dict.fromkeys(name.casefold() for name in topic.prerequisites))
                for topic in plan.topics
            }
            if len(updates) != len(plan.topics):
                raise ValidationError("Названия тем должны быть уникальны.")
            graph.update(updates)
            if any(name not in graph for names in graph.values() for name in names):
                raise ValidationError("Все предварительные темы должны существовать в проекте.")
            try:
                TopologicalSorter(graph).prepare()
            except CycleError as error:
                raise ValidationError("Зависимости между темами образуют цикл.") from error
            connection.executemany(
                """
                INSERT INTO topics(project_id, name, name_key, prerequisites) VALUES (?, ?, ?, ?)
                ON CONFLICT(project_id, name_key) DO UPDATE SET
                    name = excluded.name, prerequisites = excluded.prerequisites
                """,
                [(self.project_id, topic.name, topic.name.casefold(),
                  json.dumps(updates[topic.name.casefold()])) for topic in plan.topics],
            )

    def progress(self) -> dict:
        with self._transaction() as connection:
            topics = connection.execute(
                "SELECT * FROM topics WHERE project_id = ? ORDER BY id", (self.project_id,),
            ).fetchall()
            attempts = connection.execute(
                """
                SELECT attempts.id, quizzes.id AS quiz_id, topic_id, topics.name AS topic,
                       attempts.correct_count, attempts.question_count, attempts.created_at
                FROM attempts
                JOIN quizzes ON quizzes.id = attempts.quiz_id
                JOIN topics ON topics.id = quizzes.topic_id
                WHERE quizzes.project_id = ? ORDER BY attempts.id DESC
                """,
                (self.project_id,),
            ).fetchall()
        return _progress(topics, attempts, datetime.now(UTC))


def _progress(topics, attempts, now: datetime) -> dict:
    latest = {}
    counts = {}
    correct = total = 0
    for attempt in attempts:
        topic_id = attempt["topic_id"]
        latest.setdefault(topic_id, attempt)
        counts[topic_id] = counts.get(topic_id, 0) + 1
        correct += attempt["correct_count"]
        total += attempt["question_count"]

    names = {topic["name_key"]: topic["name"] for topic in topics}
    topic_progress = []
    for topic in topics:
        last = latest.get(topic["id"])
        percent = None
        review_at = None
        status = "not_started"
        if last:
            percent = 100 * last["correct_count"] / last["question_count"]
            review_at = datetime.fromisoformat(last["created_at"])
            if percent >= MASTERY_PERCENT:
                review_at += REVIEW_AFTER
            status = "review" if review_at <= now else "mastered"
        topic_progress.append({
            "name": topic["name"],
            "prerequisites": [names[key] for key in json.loads(topic["prerequisites"])],
            "attempt_count": counts.get(topic["id"], 0),
            "last_percent": round(percent, 1) if percent is not None else None,
            "status": status,
            "review_at": review_at.isoformat() if review_at else None,
        })

    mastered = {topic["name"] for topic in topic_progress if topic["status"] == "mastered"}
    eligible = [topic for topic in topic_progress if set(topic["prerequisites"]) <= mastered]
    review = sorted(
        (topic for topic in eligible if topic["status"] == "review"),
        key=lambda topic: (topic["last_percent"], topic["review_at"], topic["name"]),
    )
    upcoming = [topic for topic in eligible if topic["status"] == "not_started"]
    recommendation = None
    if review:
        recommendation = {"action": "review", "topic": review[0]["name"]}
    elif upcoming:
        recommendation = {"action": "study", "topic": upcoming[0]["name"]}
    return {
        "completed_quizzes": len(attempts),
        "correct_count": correct,
        "question_count": total,
        "percent": round(100 * correct / total, 1) if total else None,
        "topics": topic_progress,
        "history": [dict(row) for row in attempts],
        "recommendation": recommendation,
    }
