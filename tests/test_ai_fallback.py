from unittest.mock import Mock

import requests

from src.backend import ai
from src.backend.db import init_db
from src.backend.documents import DocumentChunk


def response(data):
    result = Mock()
    result.json.return_value = data
    return result


def test_cooldown_shared_by_search_and_chat(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    clock = Mock(return_value=100)
    monkeypatch.setattr(ai, "time", Mock(monotonic=clock))
    provider = ai.OpenRouter()
    chat = response({"choices": [{"message": {"content": '{"answer":null}'}}]})
    post = Mock(side_effect=[
        requests.Timeout(), response({"data": [{"index": 0, "embedding": [1]}]}), chat, chat,
    ])
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", Mock(return_value=response({"models": [{"name": ai.MINISTRAL}]})))
    assert provider.embed(["test"]) == [[1]]
    assert post.call_args.kwargs["json"]["model"] == ai.NOMIC
    clock.return_value = 399
    assert provider.status()["local"] and "вовремя" in provider.status()["detail"]
    provider.generate("quiz", "test", {})
    assert post.call_args.kwargs["json"]["model"] == ai.MINISTRAL
    assert not post.call_args.kwargs["headers"]
    assert "provider" not in post.call_args.kwargs["json"]
    clock.return_value = 400
    provider.generate("topics", "test", {})
    assert post.call_args.args[0].startswith("https://openrouter.ai/")
    assert not provider.status()["local"]


def test_no_key_or_ollama(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("AIDUBLER_EMBEDDING_MODEL", "test")
    provider = ai.OpenRouter()
    post = Mock(side_effect=requests.ConnectionError())
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", Mock(side_effect=requests.ConnectionError()))
    status = provider.status()
    assert not status["ai"] and "ollama pull" in status["detail"]
    db = tmp_path / "test.db"
    init_db(db)
    chunks = [DocumentChunk(1, 1, "water", "demo.txt", "1", None, 0)]
    assert ai.rank_chunks(db, 1, 1, chunks, "water", provider)[0]["id"] == 1
    assert post.call_count == 1 and post.call_args.args[0].startswith(ai.OLLAMA)


def test_missing_model_and_recovery(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    provider = ai.OpenRouter()
    monkeypatch.setattr(requests, "get", Mock(side_effect=[
        response({"models": []}), response({"models": [{"name": provider.local_model}]}),
    ]))
    assert not provider.status()["ai"]
    assert provider.status()["ai"]
