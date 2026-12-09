import argparse
import hashlib
import os
import secrets
from contextlib import closing
from pathlib import Path

from .db import connect_db, init_db
from .projects import ValidationError


DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "aidubler.db"


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def authenticate(db_path: str | Path, token: str) -> int | None:
    if len(token) != 43 or not token.isascii():
        return None
    with closing(connect_db(db_path)) as connection:
        row = connection.execute(
            "SELECT id FROM users WHERE token_hash = ?", (_token_hash(token),)
        ).fetchone()
    return row["id"] if row else None


def issue_token(db_path: str | Path, username: str, *, rotate: bool = False) -> str:
    username = username.strip()
    if not 1 <= len(username) <= 100:
        raise ValidationError("Имя пользователя должно содержать от 1 до 100 символов.")

    token = secrets.token_urlsafe(32)
    with closing(connect_db(db_path)) as connection, connection:
        if rotate:
            row = connection.execute(
                "UPDATE users SET token_hash = ? WHERE username = ?",
                (_token_hash(token), username),
            )
            if not row.rowcount:
                raise ValidationError("Пользователь не найден.")
        else:
            row = connection.execute(
                "INSERT INTO users (username, token_hash) VALUES (?, ?) ON CONFLICT(username) DO NOTHING",
                (username, _token_hash(token)),
            )
            if not row.rowcount:
                raise ValidationError("Пользователь уже существует. Для замены токена используйте rotate.")
    return token


def claim_project(db_path: str | Path, username: str, project_id: int) -> None:
    with closing(connect_db(db_path)) as connection, connection:
        user = connection.execute(
            "SELECT id FROM users WHERE username = ?", (username.strip(),)
        ).fetchone()
        if not user:
            raise ValidationError("Пользователь не найден.")
        cursor = connection.execute(
            "UPDATE projects SET owner_id = ? WHERE id = ? AND owner_id IS NULL",
            (user["id"], project_id),
        )
        if not cursor.rowcount:
            raise ValidationError("Проект не найден или уже принадлежит пользователю.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Управление локальными аккаунтами AIdubLer")
    parser.add_argument("--db", default=os.environ.get("AIDUBLER_DB", DEFAULT_DB))
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("create", "rotate", "claim"):
        subparser = commands.add_parser(command)
        subparser.add_argument("username")
        if command == "claim":
            subparser.add_argument("project_id", type=int)
    args = parser.parse_args()
    init_db(args.db)
    try:
        if args.command == "claim":
            claim_project(args.db, args.username, args.project_id)
        else:
            print(issue_token(args.db, args.username, rotate=args.command == "rotate"))
    except ValidationError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
