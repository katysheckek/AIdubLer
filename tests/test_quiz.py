"""
Тесты квизов. Не требуют ни сети, ни индекса, ни ключей:
ретривер и модель подменены заглушками.

Запуск из корня проекта:  python -m unittest tests.test_quiz -v
"""

import json
import random
import unittest

from src.ai.quiz.quiz import (
    OPTIONS_COUNT,
    InsufficientMaterialError,
    InvalidAnswersError,
    InvalidModelResponseError,
    InvalidRequestError,
    ModelUnavailableError,
    QuizAlreadySubmittedError,
    QuizError,
    QuizNotFoundError,
    QuizService,
)

CHUNKS = [
    {"text": "Молекула - мельчайшая частица вещества. " * 12,
     "source": "Химия.pdf", "location": "page:3", "distance": 0.2},
    {"text": "Атом состоит из ядра и электронов. " * 12,
     "source": "Химия.pdf", "location": "page:4", "distance": 0.3},
    {"text": "Аллотропия - существование простых веществ одного элемента. " * 8,
     "source": "Химия.docx", "location": "document", "distance": 0.4},
]


class FakeRetriever:
    def __init__(self, chunks=None, error=None):
        self.chunks = CHUNKS if chunks is None else chunks
        self.error = error
        self.calls = []

    def search(self, question, top_k=4):
        self.calls.append((question, top_k))
        if self.error:
            raise self.error
        return list(self.chunks)


class FakeLLM:
    """Отдаёт заранее заготовленные ответы по очереди. Exception бросает."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, messages):
        self.calls.append(messages)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def payload(n=3, **overrides):
    """Валидный JSON модели. правильный ответ всегда в options[0] и начинается с верно."""
    questions = []
    for i in range(1, n + 1):
        item = {
            "question": f"Вопрос {i}?",
            "options": [f"Верно {i}", f"Неверно {i}a", f"Неверно {i}b", f"Неверно {i}c"],
            "correct_index": 0,
            "explanation": f"Потому что так сказано в материале {i}.",
            "sources": ["S1"],
        }
        item.update(overrides)
        questions.append(item)
    return json.dumps({"questions": questions}, ensure_ascii=False)


def relevance_response(relevant=True):
    return json.dumps({"relevant": relevant})


def make_service(llm, retriever=None, seed=0, check_relevance=True):
    if check_relevance:
        llm.responses.insert(0, relevance_response(True))

    return QuizService(
        retriever=retriever or FakeRetriever(),
        llm=llm,
        rng=random.Random(seed),
    )


def correct_answers(service, quiz_id):
    """Правильные ответы берём из внутреннего хранилища (наружу их не отдают)."""
    quiz = service._store.get(quiz_id)
    return {q.id: q.correct_index for q in quiz.questions}


def all_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from all_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from all_keys(v)


class GenerateQuizTests(unittest.TestCase):
    def test_generates_public_quiz(self):
        service = make_service(FakeLLM(payload(3)))
        quiz = service.generate_quiz("молекула", 3)

        self.assertEqual(len(quiz["questions"]), 3)
        for q in quiz["questions"]:
            self.assertEqual(len(q["options"]), OPTIONS_COUNT)
        self.assertEqual(len(quiz["sources"]), 3)

    def test_public_view_hides_answers_and_explanations(self):
        service = make_service(FakeLLM(payload(3)))
        quiz = service.generate_quiz("молекула", 3)

        keys = set(all_keys(quiz))
        self.assertFalse(keys & {"correct_index", "explanation", "correct", "answer"})
        self.assertNotIn("Потому что", json.dumps(quiz, ensure_ascii=False))

    def test_shuffle_keeps_correct_answer_consistent(self):
        service = make_service(FakeLLM(payload(5)), seed=1)
        quiz_id = service.generate_quiz("молекула", 5)["quiz_id"]

        for q in service._store.get(quiz_id).questions:
            self.assertTrue(q.options[q.correct_index].startswith("Верно"))

    def test_accepts_json_in_markdown_fence(self):
        fenced = "Вот квиз:\n```json\n" + payload(2) + "\n```"
        service = make_service(FakeLLM(fenced))
        self.assertEqual(len(service.generate_quiz("молекула", 2)["questions"]), 2)

    def test_extra_questions_are_truncated(self):
        service = make_service(FakeLLM(payload(5)))
        self.assertEqual(len(service.generate_quiz("молекула", 3)["questions"]), 3)

    def test_retriever_gets_topic(self):
        retriever = FakeRetriever()
        make_service(FakeLLM(payload(3)), retriever).generate_quiz("  молекула  ", 3)
        self.assertEqual(retriever.calls[0][0], "молекула")

    def test_unknown_source_ids_are_dropped(self):
        service = make_service(FakeLLM(payload(2, sources=["S1", "S99", 5])))
        quiz = service.generate_quiz("молекула", 2)
        self.assertEqual(quiz["questions"][0]["sources"], ["S1"])


class InvalidRequestTests(unittest.TestCase):
    def test_empty_topic(self):
        llm = FakeLLM()
        service = make_service(llm)
        for topic in ("", "   ", None, 5):
            with self.assertRaises(InvalidRequestError):
                service.generate_quiz(topic, 3)
        self.assertEqual(llm.calls, [])

    def test_num_questions_out_of_range(self):
        service = make_service(FakeLLM())
        for n in (0, -1, 11, "3", 2.5, True):
            with self.assertRaises(InvalidRequestError):
                service.generate_quiz("молекула", n)


class InsufficientMaterialTests(unittest.TestCase):
    def assert_insufficient(self, retriever, n=3):
        llm = FakeLLM()
        service = make_service(llm, retriever)
        with self.assertRaises(InsufficientMaterialError):
            service.generate_quiz("молекула", n)
        self.assertEqual(llm.calls, [], "модель не должна вызываться без материалов")

    def test_no_chunks(self):
        self.assert_insufficient(FakeRetriever(chunks=[]))

    def test_single_chunk(self):
        self.assert_insufficient(FakeRetriever(chunks=CHUNKS[:1]))

    def test_too_little_text_for_requested_questions(self):
        short = [dict(c, text="Коротко.") for c in CHUNKS]
        self.assert_insufficient(FakeRetriever(chunks=short))

    def test_blank_chunks_are_ignored(self):
        blank = [dict(c, text="   ") for c in CHUNKS]
        self.assert_insufficient(FakeRetriever(chunks=blank))

    def test_more_questions_need_more_material(self):
        # 3 фрагмента ≈ 1.6k символов: на 3 вопроса хватает, на 10 - нет
        make_service(FakeLLM(payload(3))).generate_quiz("молекула", 3)
        self.assert_insufficient(FakeRetriever(), n=10)

    def test_retriever_failure_is_reported(self):
        self.assert_insufficient(FakeRetriever(error=RuntimeError("нет индекса")))


class InvalidModelResponseTests(unittest.TestCase):
    def assert_invalid(self, *responses):
        llm = FakeLLM(*responses)
        service = make_service(llm)
        with self.assertRaises(InvalidModelResponseError):
            service.generate_quiz("молекула", 3)
        return llm

    def test_not_json(self):
        llm = self.assert_invalid("Извините, не могу.", "Всё равно не могу.")
        self.assertEqual(len(llm.calls), 3)

    def test_empty_response(self):
        self.assert_invalid("", "")

    def test_wrong_options_count(self):
        bad = json.dumps({"questions": [
            {"question": f"В{i}?", "options": ["a", "b"], "correct_index": 0, "explanation": "e"}
            for i in range(3)
        ]})
        self.assert_invalid(bad, bad)

    def test_correct_index_out_of_range(self):
        self.assert_invalid(payload(3, correct_index=7), payload(3, correct_index=-1))

    def test_correct_index_not_int(self):
        self.assert_invalid(payload(3, correct_index="0"), payload(3, correct_index=True))

    def test_duplicate_options(self):
        self.assert_invalid(
            payload(3, options=["да", "Да", "нет", "может"]),
            payload(3, options=["да", "Да", "нет", "может"]),
        )

    def test_missing_explanation(self):
        self.assert_invalid(payload(3, explanation=""), payload(3, explanation=""))

    def test_too_few_questions(self):
        self.assert_invalid(payload(2), payload(2))

    def test_duplicate_questions(self):
        self.assert_invalid(payload(3, question="Одно и то же?"), payload(3, question="Одно и то же?"))

    def test_retry_then_success(self):
        llm = FakeLLM("не JSON", payload(3))
        quiz = make_service(llm).generate_quiz("молекула", 3)
        self.assertEqual(len(quiz["questions"]), 3)
        self.assertEqual(len(llm.calls), 3)
        # при повторе модели сообщили, что именно не так
        self.assertIn("не прошёл проверку", llm.calls[2][-1]["content"])

    def test_quiz_not_stored_when_invalid(self):
        service = make_service(FakeLLM("мусор", "мусор"))
        with self.assertRaises(InvalidModelResponseError):
            service.generate_quiz("молекула", 3)
        self.assertEqual(len(service._store._items), 0)


class ModelUnavailableTests(unittest.TestCase):
    def test_api_error_is_not_retried(self):
        llm = FakeLLM(ConnectionError("429"), payload(3))
        service = make_service(llm)
        with self.assertRaises(ModelUnavailableError):
            service.generate_quiz("молекула", 3)
        self.assertEqual(len(llm.calls), 2)


class CheckAnswersTests(unittest.TestCase):
    def setUp(self):
        self.service = make_service(FakeLLM(payload(4)))
        self.quiz = self.service.generate_quiz("молекула", 4)
        self.quiz_id = self.quiz["quiz_id"]
        self.right = correct_answers(self.service, self.quiz_id)

    def wrong_for(self, qid):
        return (self.right[qid] + 1) % OPTIONS_COUNT

    def test_all_correct(self):
        result = self.service.check_answers(self.quiz_id, dict(self.right))
        self.assertEqual(result["correct_count"], 4)
        self.assertEqual(result["total"], 4)
        self.assertEqual(result["percent"], 100.0)
        self.assertTrue(all(r["is_correct"] for r in result["results"]))

    def test_partial(self):
        answers = dict(self.right)
        answers[1] = self.wrong_for(1)
        answers[2] = self.wrong_for(2)
        result = self.service.check_answers(self.quiz_id, answers)
        self.assertEqual(result["correct_count"], 2)
        self.assertEqual(result["percent"], 50.0)
        self.assertEqual([r["is_correct"] for r in result["results"]], [False, False, True, True])

    def test_skipped_questions_count_as_wrong(self):
        result = self.service.check_answers(self.quiz_id, {1: self.right[1]})
        self.assertEqual(result["correct_count"], 1)
        self.assertEqual(result["answered"], 1)
        self.assertEqual(result["total"], 4)
        self.assertEqual(result["percent"], 25.0)

    def test_string_keys_from_json_are_accepted(self):
        answers = {str(k): v for k, v in self.right.items()}
        self.assertEqual(self.service.check_answers(self.quiz_id, answers)["correct_count"], 4)

    def test_result_does_not_leak_answers_or_explanations(self):
        result = self.service.check_answers(self.quiz_id, dict(self.right))

        self.assertEqual(
            set(result), {"quiz_id", "total", "answered", "correct_count", "percent", "results"}
        )
        self.assertFalse(set(all_keys(result)) & {"correct_index", "explanation", "correct_answer"})
        self.assertNotIn("Потому что", json.dumps(result, ensure_ascii=False))

    def test_empty_or_wrong_type_answers(self):
        for bad in ({}, None, [], [0, 1], "1", 5):
            with self.assertRaises(InvalidAnswersError, msg=repr(bad)):
                self.service.check_answers(self.quiz_id, bad)

    def test_unknown_question(self):
        for key in (99, "99", "abc", None, 0):
            with self.assertRaises(InvalidAnswersError, msg=repr(key)):
                self.service.check_answers(self.quiz_id, {key: 0})

    def test_option_out_of_range(self):
        for value in (-1, OPTIONS_COUNT, 100):
            with self.assertRaises(InvalidAnswersError, msg=repr(value)):
                self.service.check_answers(self.quiz_id, {1: value})

    def test_option_wrong_type(self):
        for value in ("1", None, 1.0, True, [1]):
            with self.assertRaises(InvalidAnswersError, msg=repr(value)):
                self.service.check_answers(self.quiz_id, {1: value})

    def test_duplicate_question_key(self):
        with self.assertRaises(InvalidAnswersError):
            self.service.check_answers(self.quiz_id, {1: 0, "1": 1})

    def test_invalid_answers_do_not_use_up_the_attempt(self):
        with self.assertRaises(InvalidAnswersError):
            self.service.check_answers(self.quiz_id, {1: 99})
        result = self.service.check_answers(self.quiz_id, dict(self.right))
        self.assertEqual(result["correct_count"], 4)

    def test_quiz_can_be_checked_only_once(self):
        self.service.check_answers(self.quiz_id, dict(self.right))
        with self.assertRaises(QuizAlreadySubmittedError):
            self.service.check_answers(self.quiz_id, dict(self.right))


class QuizNotFoundTests(unittest.TestCase):
    def test_check_unknown_quiz(self):
        service = make_service(FakeLLM())
        for quiz_id in ("нет-такого", "", None, 123):
            with self.assertRaises(QuizNotFoundError, msg=repr(quiz_id)):
                service.check_answers(quiz_id, {1: 0})

    def test_get_unknown_quiz(self):
        with self.assertRaises(QuizNotFoundError):
            make_service(FakeLLM()).get_quiz("нет-такого")

    def test_old_quizzes_are_evicted(self):
        from src.ai.quiz.quiz import (QuizStore)

        store = QuizStore(max_items=2)

        relevance = json.dumps({"relevant": True})

        service = QuizService(
            retriever=FakeRetriever(),
            llm=FakeLLM(
                relevance, payload(2),
                relevance, payload(2),
                relevance, payload(2),
            ),
            store=store,
            rng=random.Random(0),
        )
        first = service.generate_quiz("молекула", 2)["quiz_id"]
        service.generate_quiz("атом", 2)
        service.generate_quiz("аллотропия", 2)
        with self.assertRaises(QuizNotFoundError):
            service.get_quiz(first)


class ErrorContractTests(unittest.TestCase):
    def test_errors_have_stable_codes_and_dict(self):
        error = QuizNotFoundError("x")
        self.assertIsInstance(error, QuizError)
        self.assertEqual(error.to_dict(), {"error": "quiz_not_found", "message": "x"})

        codes = {
            cls.code for cls in (
                InvalidRequestError, InsufficientMaterialError, ModelUnavailableError,
                InvalidModelResponseError, InvalidAnswersError, QuizNotFoundError,
                QuizAlreadySubmittedError,
            )
        }
        self.assertEqual(len(codes), 7)

class TopicRelevanceTests(unittest.TestCase):

    def test_irrelevant_topic_is_rejected_before_question_generation(self):
        llm = FakeLLM(
            relevance_response(False),
            payload(3),
        )
        service = make_service(
            llm,
            check_relevance=False,
        )

        with self.assertRaises(InsufficientMaterialError) as ctx:
            service.generate_quiz("яблоко", 3)

        self.assertIn("нет достаточной информации", str(ctx.exception))
        self.assertEqual(len(llm.calls), 1)
        self.assertEqual(len(service._store._items), 0)

    def test_relevant_topic_with_profanity_is_accepted(self):
        chunks = [
            {
                "text": (
                    "Слово «жопа» относится к грубой разговорной лексике. "
                    "Оно употребляется в разговорной речи. " * 15
                ),
                "source": "Русский язык.pdf",
                "location": "page:1",
                "distance": 0.1,
            },
            {
                "text": (
                    "Это слово имеет стилистическую окраску и относится "
                    "к просторечным выражениям. " * 15
                ),
                "source": "Русский язык.pdf",
                "location": "page:2",
                "distance": 0.2,
            },
        ]

        llm = FakeLLM(
            relevance_response(True),
            payload(3),
        )
        service = make_service(
            llm,
            retriever=FakeRetriever(chunks=chunks),
            check_relevance=False,
        )

        quiz = service.generate_quiz("жопа", 3)

        self.assertEqual(len(quiz["questions"]), 3)
        self.assertEqual(len(llm.calls), 2)

    def test_profane_topic_without_material_coverage_is_rejected(self):
        llm = FakeLLM(relevance_response(False), payload(3))
        service = make_service(llm, check_relevance=False)

        with self.assertRaises(InsufficientMaterialError):
            service.generate_quiz("жопа", 3)

        self.assertEqual(len(llm.calls), 1)
        self.assertEqual(len(service._store._items), 0)

    def test_invalid_relevance_response_is_rejected(self):
        llm = FakeLLM("не JSON")
        service = make_service(llm, check_relevance=False)

        with self.assertRaises(InvalidModelResponseError):
            service.generate_quiz("молекула", 3)

        self.assertEqual(len(llm.calls), 1)

if __name__ == "__main__":
    unittest.main()
