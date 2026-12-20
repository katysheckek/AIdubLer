import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from email.header import Header
from pathlib import Path
from urllib.parse import quote

import pymupdf
import pytest
from fastapi.testclient import TestClient

from src.backend.accounts import claim_project, issue_token
from src.backend.ai import AIUnavailableError, OpenRouter
from src.backend.db import connect_db, init_db
from src.main import create_app


ROOT = Path(__file__).resolve().parents[1]
DEMO_PDF = ROOT / "materials" / "Химия. Вещество.pdf"


class TutorProvider:
    embedding_model = "test-chemistry"

    def __init__(self):
        self.calls = []
        self.embedding_batches = []

    def embed(self, texts):
        self.embedding_batches.append(len(texts))
        return [
            [0, 0, 1] if text == "папоротники" else
            [1, 0, 0] if "веществ" in text.casefold() else [0, 1, 0]
            for text in texts
        ]

    def generate(self, purpose, instruction, payload):
        self.calls.append((purpose, payload))
        if purpose == "tutor":
            return json.dumps({"answer": "Свойства веществ описаны в материале [S1]."})
        if purpose == "quiz_topic":
            return json.dumps({"relevant": True, "quote": payload["sources"][0]["text"][:75]})
        if purpose == "topics":
            return json.dumps({"topics": [
                {"name": "Вещества", "prerequisites": []},
                {"name": "Смеси", "prerequisites": ["Вещества"]},
            ]})
        return json.dumps({"questions": [
            {"text": "Какие признаки можно наблюдать?", "options": ["Цвет", "Запах", "Год"],
             "correct_options": [0, 1], "explanation": "Цвет и запах — признаки вещества.",
             "source_id": "S1"},
        ]})


@pytest.fixture
def backend(tmp_path):
    db = tmp_path / "aidubler.db"
    uploads = tmp_path / "uploads"
    provider = TutorProvider()
    init_db(db)
    auth = {"Authorization": f"Bearer {issue_token(db, 'student')}"}
    other_auth = {"Authorization": f"Bearer {issue_token(db, 'another')}"}
    with TestClient(create_app(db, uploads, provider=provider), headers=auth) as client:
        yield client, db, uploads, provider, auth, other_auth


def new_project(client):
    response = client.post("/projects", json={"name": "Химия", "goal": "Разобраться в свойствах"})
    assert response.status_code == 201, response.text
    return f"/projects/{response.json()['id']}"


def upload(client, project, path=DEMO_PDF):
    with path.open("rb") as file:
        response = client.post(f"{project}/documents", files={"file": (path.name, file)})
    assert response.status_code == 201, response.text
    return response.json()


def new_quiz(client, project):
    result = client.post(f"{project}/quizzes", json={"topic": "Вещества", "num_questions": 1})
    assert result.status_code == 201, result.text
    return result.json()


def test_learning_cycle_and_restart(backend):
    client, db, uploads, provider, auth, _ = backend
    project = new_project(client)
    document = upload(client, project)
    assert Path(document["storage_path"]).read_bytes() == DEMO_PDF.read_bytes()

    progress = client.get(f"{project}/progress").json()
    assert progress["completed_quizzes"] == 0
    assert progress["percent"] is None
    topics = client.post(f"{project}/topics/analyze")
    assert topics.status_code == 200 and len(topics.json()) == 2
    progress = client.get(f"{project}/progress").json()
    assert progress["recommendation"] == {"action": "study", "topic": "Вещества"}

    conversation = client.post(f"{project}/conversations", json={"title": "Свойства веществ"}).json()
    url = f"{project}/conversations/{conversation['id']}"
    exchange = client.post(f"{url}/messages", json={"content": "Что такое вещество?"})
    assert exchange.status_code == 201, exchange.text
    assistant = exchange.json()["assistant"]
    assert assistant["status"] == "ok" and "[S1]" in assistant["content"]
    assert assistant["sources"][0]["source"] == DEMO_PDF.name
    assert assistant["sources"][0]["page_number"] > 0
    assert client.patch(url, json={"title": "Конспект"}).json()["title"] == "Конспект"

    quiz = new_quiz(client, project)
    assert quiz["questions"][0]["multiple"]
    assert "correct_options" not in quiz["questions"][0]
    assert "explanation" not in quiz["questions"][0]
    attempt_url = f"{project}/quizzes/{quiz['id']}/attempt"
    assert client.post(attempt_url, json={"answers": {"1": [7]}}).status_code == 400
    assert client.post(attempt_url, json={"answers": {"1": [True]}}).status_code == 422
    assert client.get(attempt_url).status_code == 404
    result = client.post(attempt_url, json={"answers": {"1": [1, 0]}})
    assert result.status_code == 200, result.text
    assert result.json()["percent"] == 100
    assert result.json()["feedback"][0]["correct_options"] == [0, 1]
    assert result.json()["feedback"][0]["explanation"]
    assert client.post(attempt_url, json={"answers": {"1": [0, 1]}}).json() == result.json()
    assert client.post(attempt_url, json={"answers": {"1": [0]}}).status_code == 409
    assert sum(size > 1 for size in provider.embedding_batches) == 1

    new_provider = TutorProvider()
    with TestClient(create_app(db, uploads, provider=new_provider), headers=auth) as restarted:
        assert restarted.get(url).json()["messages"] == list(exchange.json().values())
        assert restarted.get(url).json()["title"] == "Конспект"
        assert restarted.get(attempt_url).json() == result.json()
        assert restarted.get(f"{project}/quizzes/{quiz['id']}").json()["submitted"]
        progress = restarted.get(f"{project}/progress").json()
        assert progress["completed_quizzes"] == 1
        assert progress["topics"][0]["status"] == "mastered"
        assert progress["recommendation"] == {"action": "study", "topic": "Смеси"}
        assert restarted.get(f"{project}/search", params={"q": "вещества"}).json()
        assert new_provider.embedding_batches == [1]

    with closing(connect_db(db)) as connection, connection:
        connection.execute("UPDATE attempts SET created_at = '2020-01-01T00:00:00+00:00'")
    assert client.get(f"{project}/progress").json()["recommendation"] == {
        "action": "review", "topic": "Вещества",
    }


def test_project_isolation_and_cascade(backend):
    client, db, _, _, _, other_auth = backend
    first, second = new_project(client), new_project(client)
    document = upload(client, first)
    conversation = client.post(f"{first}/conversations", json={}).json()
    quiz = new_quiz(client, first)
    quiz_path = f"{first}/quizzes/{quiz['id']}"
    assert client.post(f"{quiz_path}/attempt", json={"answers": {"1": [0]}}).json()["percent"] == 0
    assert client.get(f"{first}/progress").json()["recommendation"]["action"] == "review"
    for path in ("", "/documents", "/chunks", "/conversations", "/quizzes", "/topics", "/progress",
                 f"/conversations/{conversation['id']}", f"/quizzes/{quiz['id']}/attempt"):
        assert client.get(f"{first}{path}", headers=other_auth).status_code == 404
    assert client.get("/projects", headers=other_auth).json() == []
    assert client.get("/projects", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert client.delete(first, headers=other_auth).status_code == 404
    assert client.get(f"{second}/quizzes/{quiz['id']}").status_code == 404
    assert client.get(f"{second}/conversations/{conversation['id']}").status_code == 404
    assert client.get(f"{second}/search", params={"q": "вещества"}).json() == []
    assert client.delete(quiz_path).status_code == 409
    assert client.delete(first).status_code == 204
    assert not Path(document["storage_path"]).exists()
    with closing(connect_db(db)) as connection:
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
        for table in ("attempts", "quizzes", "conversations", "topics", "documents", "chunk_embeddings"):
            assert connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    assert client.get(second).status_code == 200


def test_local_demo_citation_and_unknown_question(backend):
    client, _, _, provider, _, other_auth = backend
    assert client.get("/").status_code == 200
    project = new_project(client)
    document = upload(client, project)
    thread = client.post(f"{project}/conversations", json={}).json()
    url = f"{project}/conversations/{thread['id']}/messages"
    reply = client.post(url, json={"content": "Что такое валентность?", "local": True}).json()["assistant"]
    assert reply["status"] == "excerpt"
    assert "способность атома" in reply["content"]
    assert reply["sources"][0]["page_number"] == 4
    pages = f"{project}/documents/{document['id']}/pages"
    assert client.get(f"{pages}/4").content.startswith(b"\x89PNG")
    assert client.get(f"{pages}/4", headers=other_auth).status_code == 404
    assert client.get(f"{pages}/8").status_code == 404
    second = client.post(url, json={"content": "Сколько спутников у Марса?", "local": True}).json()
    assert second["assistant"]["status"] == "no_context"
    assert second["assistant"]["sources"] == []
    assert not provider.calls and not provider.embedding_batches


@pytest.mark.parametrize("filename, status", [("bad.pdf", 400), ("bad.txt", 415), ("empty.pdf", 400)])
def test_failed_upload_has_no_side_effects(backend, filename, status):
    client, _, storage, _, _, _ = backend
    project = new_project(client)
    response = client.post(f"{project}/documents", files={"file": (filename, b"" if "empty" in filename else b"bad")})
    assert response.status_code == status
    assert client.get(f"{project}/documents").json() == []
    assert client.get(f"{project}/chunks").json() == []
    assert not [item for item in storage.rglob("*") if item.is_file()]


def test_upload_requires_extractable_text_and_respects_size(backend, monkeypatch):
    client, _, storage, _, _, _ = backend
    project = new_project(client)
    with pymupdf.open() as pdf:
        pdf.new_page()
        blank = pdf.tobytes()
    assert client.post(f"{project}/documents", files={"file": ("blank.pdf", blank)}).status_code == 400
    monkeypatch.setattr("src.backend.documents.MAX_UPLOAD_BYTES", 10)
    assert client.post(f"{project}/documents", files={"file": ("large.pdf", blank)}).status_code == 413
    assert client.get(f"{project}/documents").json() == []
    assert not [item for item in storage.rglob("*") if item.is_file()]


def test_powershell_multipart_cyrillic_filename(backend):
    client, *_ = backend
    project = new_project(client)
    encoded_name = Header(DEMO_PDF.name, "utf-8").encode(maxlinelen=1000)
    part = (
        f'--test-boundary\r\nContent-Disposition: form-data; name="file"; filename="{encoded_name}"; '
        f"filename*=utf-8''{quote(DEMO_PDF.name)}\r\nContent-Type: application/pdf\r\n\r\n"
    ).encode("ascii")
    response = client.post(
        f"{project}/documents",
        headers={"Content-Type": "multipart/form-data; boundary=test-boundary"},
        content=part + DEMO_PDF.read_bytes() + b"\r\n--test-boundary--\r\n",
    )
    assert response.status_code == 201, response.text
    assert response.json()["original_filename"] == DEMO_PDF.name


@pytest.mark.parametrize("extension", ["docx", "pptx"])
def test_office_materials(backend, extension):
    client, *_ = backend
    project = new_project(client)
    path = next((ROOT / "materials").glob(f"*.{extension}"))
    upload(client, project, path)
    chunks = client.get(f"{project}/chunks").json()
    assert chunks and all(chunk["source"] == path.name and chunk["page_number"] is None for chunk in chunks)
    assert all(chunk["location"] == "document" or chunk["location"].startswith("slide:") for chunk in chunks)


def test_nonmatching_and_unverified_tutor(backend, monkeypatch):
    client, _, _, provider, _, _ = backend
    project = new_project(client)
    url = f"{project}/conversations/" + client.post(f"{project}/conversations", json={}).json()["id"]
    result = client.post(f"{url}/messages", json={"content": "Вещества?"})
    assert result.json()["assistant"]["status"] == "no_context"
    assert not provider.calls
    assert client.post(f"{project}/quizzes", json={"topic": "Вещества", "num_questions": 1}).status_code == 400
    upload(client, project)
    unknown = client.get(f"{project}/search", params={"q": "папоротники"})
    assert unknown.status_code == 200 and unknown.json() == []
    monkeypatch.setattr(provider, "generate", lambda *_: '{"answer":"Написано в [S999]."}')
    result = client.post(f"{url}/messages", json={"content": "Что такое вещество?"})
    assistant = result.json()["assistant"]
    assert assistant["status"] == "unverified" and "S999" not in assistant["content"]
    assert assistant["sources"] == []

    monkeypatch.setattr(provider, "generate", lambda *_: "broken")
    assert client.post(f"{project}/quizzes", json={"topic": "Вещества", "num_questions": 1}).status_code == 502
    assert client.get(f"{project}/quizzes").json() == []

    def offline(*_):
        raise AIUnavailableError("Модель недоступна")

    monkeypatch.setattr(provider, "generate", offline)
    assert client.post(f"{url}/messages", json={"content": "Что такое вещество?"}).status_code == 503
    assert len(client.get(url).json()["messages"]) == 4
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404


def test_topic_graph_update_is_atomic(backend):
    client, *_ = backend
    project = new_project(client)
    url = f"{project}/topics"
    result = client.put(url, json={"topics": [{"name": "A"}, {"name": "B", "prerequisites": ["a"]}]})
    assert result.status_code == 200
    for prerequisite in ("B", "Unknown"):
        invalid = client.put(url, json={"topics": [{"name": "A", "prerequisites": [prerequisite]}]})
        assert invalid.status_code == 400
        assert client.get(url).json() == result.json()


def test_parallel_submissions_only_count_once(backend):
    client, *_ = backend
    project = new_project(client)
    upload(client, project)
    quiz = new_quiz(client, project)
    path = f"{project}/quizzes/{quiz['id']}/attempt"

    def submit(choices):
        return client.post(path, json={"answers": {"1": choices}})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, ([0], [1, 0])))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert client.get(f"{project}/progress").json()["completed_quizzes"] == 1


def test_legacy_db_and_token_rotation(tmp_path):
    db = tmp_path / "legacy.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute(
            """CREATE TABLE projects (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, goal TEXT NOT NULL,
                description TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )"""
        )
        connection.execute("INSERT INTO projects VALUES (1, 'Старый проект', '', '', 'date', 'date')")
    init_db(db)
    token = issue_token(db, "student")
    with TestClient(create_app(db, tmp_path / "uploads"), headers={"Authorization": f"Bearer {token}"}) as client:
        assert client.get("/projects/1").status_code == 404
        claim_project(db, "student", 1)
        assert client.get("/projects/1").json()["name"] == "Старый проект"
        replacement = issue_token(db, "student", rotate=True)
        assert client.get("/projects/1").status_code == 401
        assert client.get("/projects/1", headers={"Authorization": f"Bearer {replacement}"}).status_code == 200


def test_openrouter_request_contract(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-test-key")
    monkeypatch.setenv("AIDUBLER_CHAT_MODEL", "test/chat")
    monkeypatch.setenv("AIDUBLER_EMBEDDING_MODEL", "test/embed")
    monkeypatch.delenv("AI_TUTOR_MODELS", raising=False)
    payloads = []

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            if "embeddings" in payloads[-1][0]:
                return {"data": [{"index": 1, "embedding": [0, 1]}, {"index": 0, "embedding": [1, 0]}]}
            return {"choices": [{"message": {"content": '{"answer": null}'}}]}

    def fake_post(url, **kwargs):
        assert kwargs["headers"]["Authorization"] == "Bearer fake-test-key"
        payloads.append((url, kwargs["json"]))
        return FakeResponse()

    monkeypatch.setattr("src.backend.ai.requests.post", fake_post)
    provider = OpenRouter()
    assert provider.embed(["one", "two"]) == [[1, 0], [0, 1]]
    assert provider.generate("tutor", "instruction", {"question": "hello"}) == '{"answer": null}'
    assert payloads[0][0].endswith("/embeddings") and payloads[0][1]["model"] == "test/embed"
    assert payloads[1][0].endswith("/chat/completions") and payloads[1][1]["model"] == "test/chat"



def test_delete_source_is_scoped_and_preserves_chat(backend):
    client, db, _, _, _, other_auth = backend
    project = new_project(client)
    doc = upload(client, project)
    url = f"{project}/documents/{doc['id']}"
    thread = client.post(f"{project}/conversations", json={"title": "Вопрос"}).json()
    chat = f"{project}/conversations/{thread['id']}"
    assert client.post(f"{chat}/messages", json={"content": "Что такое вещество?"}).status_code == 201
    assert client.delete(url, headers=other_auth).status_code == 404
    assert Path(doc["storage_path"]).is_file()
    assert client.delete(url).status_code == 204
    assert not Path(doc["storage_path"]).exists()
    assert client.get(f"{project}/documents").json() == []
    assert client.get(f"{project}/chunks").json() == []
    assert len(client.get(chat).json()["messages"]) == 2
    with closing(connect_db(db)) as connection:
        assert not connection.execute("SELECT * FROM chunk_embeddings").fetchall()
    assert upload(client, project)["id"] != doc["id"]
    assert client.delete(url).status_code == 404


def test_voice_routes(backend, monkeypatch):
    client = backend[0]

    def speak(text, speaker):
        assert speaker == "eugene"
        return text.encode()

    monkeypatch.setattr("src.main.synthesize", speak)
    monkeypatch.setattr("src.main.transcribe", lambda data: data.decode())
    result = client.post("/voice/speak", json={"text": "Привет"})
    assert result.headers["content-type"] == "audio/wav"
    assert result.content.decode() == "Привет"
    assert client.post("/voice/transcribe", files={"file": ("sample.webm", b"test")}).json() == {"text": "test"}
    assert client.post("/voice/speak", json={"text": "test"}, headers={"Authorization": "Bearer bad"}).status_code == 401



@pytest.mark.parametrize("answer", [None, "Это мельчайшая частица вещества."])
def test_molecule_definition_when_tutor_omits_reference(backend, monkeypatch, answer):
    client, _, _, provider, _, _ = backend
    project = new_project(client)
    doc = upload(client, project)
    thread = client.post(f"{project}/conversations", json={}).json()
    monkeypatch.setattr(provider, "generate", lambda *_: json.dumps({"answer": answer}))
    response = client.post(f"{project}/conversations/{thread['id']}/messages",
                           json={"content": "что такое молекула"})
    reply = response.json()["assistant"]
    assert reply["status"] == "excerpt"
    assert "мельчайшая частица вещества" in reply["content"]
    assert reply["sources"][0]["document_id"] == doc["id"]
    assert reply["sources"][0]["page_number"] == 4



def test_vocabulary_is_limited_to_owned_project(backend, monkeypatch):
    client, _, _, _, _, other_auth = backend
    project = new_project(client)
    upload(client, project)
    monkeypatch.setattr("src.main.transcribe", lambda data, hints: hints)
    url = "/voice/transcribe?project_id=" + project.split("/")[-1]
    audio = {"file": ("sample.webm", b"test")}
    assert "молекула" in client.post(url, files=audio).json()["text"]
    assert client.post(url, files=audio, headers=other_auth).status_code == 404



def test_old_tabs_cannot_trigger_partial_transcription(backend, monkeypatch):
    client = backend[0]
    monkeypatch.setattr("src.main.transcribe", lambda *args: pytest.fail("Unexpected transcription"))
    result = client.post("/voice/transcribe?preview=true", files={"file": ("sample.webm", b"partial")})
    assert result.json() == {"text": ""}



def test_tutor_separates_small_talk_new_topics_and_followups(backend):
    client, _, _, provider, _, _ = backend
    project = new_project(client)
    upload(client, project)
    thread = client.post(project + "/conversations", json={}).json()
    url = f"{project}/conversations/{thread['id']}/messages"

    def ask(text):
        return client.post(url, json={"content": text}).json()["assistant"]

    for _ in range(4):
        ask("Что такое ионы?")
    before = len(provider.calls), len(provider.embedding_batches)
    for question in ("Как у тебя дела?", "Как дела", "Привет, как дела?"):
        answer = ask(question)
        assert answer["status"] == "conversation" and not answer["sources"]
    assert before == (len(provider.calls), len(provider.embedding_batches))
    ask("Привет, что такое молекула?")
    assert provider.calls[-1][1]["history"] == []
    ask("Объясни проще.")
    history = provider.calls[-1][1]["history"]
    assert len(history) == 2 and "молекула" in history[0]["content"]
    assert "[S1]" not in history[1]["content"]
    ask("Как образуются ионы?")
    assert provider.calls[-1][1]["history"] == []



def test_banter_does_not_cite_materials(backend, monkeypatch):
    client, _, _, provider, _, _ = backend
    project = new_project(client)
    upload(client, project)
    thread = client.post(project + "/conversations", json={}).json()
    url = f"{project}/conversations/{thread['id']}"

    def ask(text):
        return client.post(url + "/messages", json={"content": text}).json()["assistant"]

    for question in ("Как зовут твою мамку?", "Как за эту мамку?"):
        reply = ask(question)
        assert reply["content"] == "Мамку? Серьёзно?"
        assert reply["sources"] == []
    assert not provider.calls and not provider.embedding_batches
    monkeypatch.setattr(provider, "generate", lambda *_: json.dumps({
        "kind": "conversation", "answer": "А ты с подвохом спрашиваешь? [S1]"}))
    reply = ask("Как у тебя с юмором?")
    assert reply["status"] == "conversation" and not reply["sources"]
    assert reply["content"] == "А ты с подвохом спрашиваешь?"
    assert client.get(url).json()["messages"][-1]["sources"] == []

@pytest.mark.parametrize("decision, expected", [
    ({"relevant": False}, 400),
    ({"relevant": True, "quote": "Вымышленная цитата про барбекю"}, 502),
    ({"relevant": "false"}, 502),
])
def test_quiz_requires_topic_evidence_before_generation(backend, monkeypatch, decision, expected):
    client, _, _, provider, _, _ = backend
    project = new_project(client)
    upload(client, project)

    def verify(purpose, instruction, payload):
        assert purpose == "quiz_topic"
        assert payload["topic"] == "Вещества"
        assert payload["project"]["name"] == "Химия"
        assert payload["sources"]
        return json.dumps(decision)

    monkeypatch.setattr(provider, "generate", verify)
    result = client.post(project + "/quizzes", json={"topic": "Вещества", "num_questions": 1})
    assert result.status_code == expected
    assert client.get(project + "/quizzes").json() == []
    assert client.get(project + "/progress").json()["topics"] == []



@pytest.mark.parametrize("topic,count", [("кровь", 1), ("барбекю", 3), ("химия барбекю", 1), ("валентность", 10)])
def test_quiz_requires_enough_mentions_before_ai(backend, topic, count):
    client, _, _, provider, _, _ = backend
    project = new_project(client)
    upload(client, project)
    response = client.post(project + "/quizzes", json={"topic": topic, "num_questions": count})
    assert response.status_code == 400
    assert ("— 9" if topic == "валентность" else "— 0") in response.json()["detail"]
    assert not provider.calls and not provider.embedding_batches
    assert client.get(project + "/quizzes").json() == []


def test_quiz_counts_related_words_once_across_overlaps_and_copies():
    from src.ai.fragmentation.chunking import chunk_documents
    from src.backend.documents import DocumentChunk
    from src.backend.projects import ValidationError
    from src.backend.topic_terms import require_topic_mentions

    text = "слово " * 175 + "Молекула, молекулы и молекулярная масса. " + "текст " * 80
    parts = chunk_documents([{"text": text, "source": "a", "location": "document"}])
    assert sum("Молекула" in part["text"] for part in parts) == 2
    chunks = [DocumentChunk(id=i, document_id=doc, page_number=None, **part)
              for doc in (1, 2) for i, part in enumerate(parts)]
    require_topic_mentions(chunks, "молекула", 3)
    with pytest.raises(ValidationError, match="— 3"):
        require_topic_mentions(chunks, "молекула", 4)


def test_duplicate_text_ignores_filename_and_metadata(backend):
    from io import BytesIO
    from docx import Document

    client, _, uploads, *_ = backend
    project = new_project(client)
    def send(target, name, text):
        doc = Document()
        doc.add_paragraph(text)
        doc.core_properties.title = name
        data = BytesIO()
        doc.save(data)
        return client.post(target + "/documents", files={"file": (name, data.getvalue())})

    assert send(project, "first.docx", "Атом и молекула").status_code == 201
    second = send(project, "copy.docx", "Атом   и молекула")
    assert second.status_code == 400 and "first.docx" in second.json()["detail"]
    assert len(list(uploads.rglob("*.docx"))) == 1
    assert send(project, "first.docx", "Другой текст").status_code == 201
    other = client.post("/projects", json={"name": "Другой проект"}).json()["id"]
    assert send(f"/projects/{other}", "copy.docx", "Атом и молекула").status_code == 201


def test_parallel_duplicate_uploads(backend):
    client, _, uploads, *_ = backend
    project = new_project(client)
    def send(name):
        return client.post(project + "/documents", files={"file": (name, DEMO_PDF.read_bytes())})

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(send, ["a.pdf", "b.pdf"]))
    assert sorted(result.status_code for result in results) == [201, 400]
    assert len(client.get(project + "/documents").json()) == 1
    assert len(list(uploads.rglob("*.pdf"))) == 1
