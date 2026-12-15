import socket
import webbrowser
from pathlib import Path

import uvicorn

from src.backend.accounts import issue_token
from src.backend.db import init_db
from src.backend.projects import ValidationError
from src.main import create_app


def main():
    folder = Path(__file__).resolve().parent / "work" / "demo"
    db = folder / "study.db"
    init_db(db)
    app = create_app(db, folder / "uploads")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 8010))
        try:
            token = issue_token(db, "demo")
        except ValidationError:
            token = issue_token(db, "demo", rotate=True)
        server = uvicorn.Server(uvicorn.Config(app, access_log=False))
        listener.listen()
        webbrowser.open(f"http://127.0.0.1:8010/#token={token}")
        server.run(sockets=[listener])


if __name__ == "__main__":
    main()
