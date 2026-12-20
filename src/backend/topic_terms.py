"""Check quiz coverage across the project before any AI requests."""

import re
from collections import Counter
from itertools import groupby

import snowballstemmer

from .documents import DocumentChunk, material_text
from .projects import ValidationError


_IGNORE = set("""
а и или в во из от об о на для до по над под между с со у к ко при без через про
как что такое это тема теме тест вопросы вопрос the of and in on
""".split())


def _words(text):
    return re.findall(r"[^\W_]+", text.casefold().replace("ё", "е"))


def _root(word, stemmer):
    if not re.fullmatch("[а-я]+", word):
        return word
    stem = stemmer.stemWord(word)
    # Snowball sometimes reads a short noun ending as a case suffix (атом → ат).
    if len(stem) < 3:
        return word
    # Common noun/adjective families: химия/химический, молекула/молекулярный.
    return re.sub(r"(?<=[а-я]{3})(?:ическ|ярн|ян|изац|изирова|н)$", "", stem)


def require_topic_mentions(chunks: list[DocumentChunk], topic: str, count: int) -> None:
    stemmer = snowballstemmer.stemmer("russian")
    terms = {_root(w, stemmer): w for w in _words(topic) if w not in _IGNORE}
    if not terms:
        raise ValidationError("Укажите конкретную тему теста.")
    words = Counter()
    seen = set()
    for _, parts in groupby(chunks, key=lambda chunk: chunk.document_id):
        text = material_text((part.chunk_index, part.text) for part in parts)
        if text not in seen:
            seen.add(text)
            words.update(_words(text))

    hits = Counter()
    for word, frequency in words.items():
        root = _root(word, stemmer)
        if root in terms:
            hits[root] += frequency
    missing = [f"«{word}» — {hits[root]}" for root, word in terms.items() if hits[root] < count]
    if missing:
        raise ValidationError(
            f"Минимум упоминаний каждого ключевого слова с учётом родственных форм — {count}. "
            "Найдено в материалах: " + ", ".join(missing) +
            (". Измените тему или добавьте материалы." if any(not hits[root] for root in terms) else
             ". Уменьшите число вопросов, измените тему или добавьте материалы.")
        )
