import sqlite3
from contextlib import closing
from pathlib import Path


LEARNING_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        token_hash TEXT NOT NULL UNIQUE
    )""",
    """CREATE TABLE IF NOT EXISTS conversations (
        id TEXT PRIMARY KEY NOT NULL,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        title TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""",
    """CREATE INDEX IF NOT EXISTS conversations_project_idx
        ON conversations(project_id, created_at)""",
    """CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
        content TEXT NOT NULL,
        status TEXT,
        sources TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL
    )""",
    """CREATE INDEX IF NOT EXISTS messages_conversation_idx
        ON messages(conversation_id, id)""",
    """CREATE TABLE IF NOT EXISTS topics (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        name_key TEXT NOT NULL,
        prerequisites TEXT NOT NULL DEFAULT '[]',
        UNIQUE (project_id, name_key),
        UNIQUE (project_id, id)
    )""",
    """CREATE TABLE IF NOT EXISTS quizzes (
        id TEXT PRIMARY KEY NOT NULL,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        topic_id INTEGER NOT NULL,
        questions TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY (project_id, topic_id) REFERENCES topics(project_id, id)
    )""",
    """CREATE INDEX IF NOT EXISTS quizzes_project_idx ON quizzes(project_id, created_at)""",
    """CREATE TABLE IF NOT EXISTS attempts (
        id INTEGER PRIMARY KEY,
        quiz_id TEXT NOT NULL UNIQUE REFERENCES quizzes(id) ON DELETE CASCADE,
        answers TEXT NOT NULL,
        correct_count INTEGER NOT NULL,
        question_count INTEGER NOT NULL,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS chunk_embeddings (
        chunk_id INTEGER NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
        model TEXT NOT NULL,
        vector TEXT NOT NULL,
        PRIMARY KEY (chunk_id, model)
    )""",
)


def connect_db(db_path: str | Path) -> sqlite3.Connection:
    """Открывает БД и включает проверку связей между таблицами."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db(db_path: str | Path) -> None:
    """Создаёт таблицы, сохраняя существующие данные."""
    with closing(connect_db(db_path)) as connection:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
                    goal TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY,
                    project_id INTEGER NOT NULL
                        REFERENCES projects(id) ON DELETE CASCADE,
                    original_filename TEXT NOT NULL,
                    storage_path TEXT NOT NULL UNIQUE,
                    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
                    created_at TEXT NOT NULL
                )
                """
            )
            for statement in LEARNING_SCHEMA:
                connection.execute(statement)
            columns = connection.execute("PRAGMA table_info(projects)")
            if not any(row["name"] == "owner_id" for row in columns):
                connection.execute(
                    "ALTER TABLE projects ADD COLUMN owner_id INTEGER REFERENCES users(id)"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS projects_owner_idx ON projects(owner_id)"
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS documents_project_id_idx
                ON documents(project_id)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS document_chunks (
                    id INTEGER PRIMARY KEY,
                    document_id INTEGER NOT NULL
                        REFERENCES documents(id) ON DELETE CASCADE,
                    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
                    source TEXT NOT NULL,
                    location TEXT NOT NULL,
                    page_number INTEGER CHECK (page_number > 0),
                    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
                    UNIQUE (document_id, location, chunk_index)
                )
                """
            )
