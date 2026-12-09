import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.backend.accounts import DEFAULT_DB, authenticate
from src.backend.ai import AIResponseError, AIUnavailableError, OpenRouter, Provider
from src.backend.contracts import ProjectCreate, ProjectUpdate
from src.backend.db import init_db
from src.backend.documents import (
    Document,
    DocumentChunk,
    DocumentTooLargeError,
    UnsupportedFormatError,
    list_documents,
    list_project_chunks,
    upload_document,
)
from src.backend.learning import LearningConflictError, LearningRecordNotFoundError
from src.backend.learning_api import learning_router
from src.backend.projects import (
    Project,
    ProjectNotFoundError,
    ValidationError,
    create_project,
    delete_project,
    get_project,
    list_projects,
    update_project,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def create_app(
    db_path: str | Path | None = None,
    storage_dir: str | Path | None = None,
    *,
    provider: Provider | None = None,
) -> FastAPI:
    load_dotenv(PROJECT_ROOT / ".env")
    db_path = db_path or os.environ.get("AIDUBLER_DB", DEFAULT_DB)
    storage_dir = storage_dir or os.environ.get("AIDUBLER_UPLOADS", PROJECT_ROOT / "data" / "uploads")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db(db_path)
        yield

    app = FastAPI(title="AIdubLer", lifespan=lifespan)
    bearer = HTTPBearer(auto_error=False)

    def current_owner(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> int:
        owner_id = authenticate(db_path, credentials.credentials) if credentials else None
        if owner_id is None:
            raise HTTPException(401, "Требуется действующий токен.", headers={"WWW-Authenticate": "Bearer"})
        return owner_id

    Owner = Annotated[int, Depends(current_owner)]

    @app.exception_handler(LearningRecordNotFoundError)
    @app.exception_handler(ProjectNotFoundError)
    async def missing_record(request: Request, error: LookupError):
        return JSONResponse(status_code=404, content={"detail": str(error)})

    @app.exception_handler(UnsupportedFormatError)
    async def unsupported_format(request: Request, error: UnsupportedFormatError):
        return JSONResponse(status_code=415, content={"detail": str(error)})

    @app.exception_handler(DocumentTooLargeError)
    async def oversized_document(request: Request, error: DocumentTooLargeError):
        return JSONResponse(status_code=413, content={"detail": str(error)})

    @app.exception_handler(ValidationError)
    async def invalid_input(request: Request, error: ValidationError):
        return JSONResponse(status_code=400, content={"detail": str(error)})

    @app.exception_handler(LearningConflictError)
    async def conflict(request: Request, error: LearningConflictError):
        return JSONResponse(status_code=409, content={"detail": str(error)})

    @app.exception_handler(AIResponseError)
    async def invalid_ai_response(request: Request, error: AIResponseError):
        return JSONResponse(status_code=502, content={"detail": str(error)})

    @app.exception_handler(AIUnavailableError)
    async def ai_unavailable(request: Request, error: AIUnavailableError):
        return JSONResponse(status_code=503, content={"detail": str(error)})

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/projects", status_code=201, tags=["Проекты"])
    def create(body: ProjectCreate, owner_id: Owner) -> Project:
        return create_project(db_path, **body.model_dump(), owner_id=owner_id)

    @app.get("/projects", tags=["Проекты"])
    def projects(owner_id: Owner) -> list[Project]:
        return list_projects(db_path, owner_id=owner_id)

    @app.get("/projects/{project_id}", tags=["Проекты"])
    def project(project_id: int, owner_id: Owner) -> Project:
        return get_project(db_path, project_id, owner_id=owner_id)

    @app.patch("/projects/{project_id}", tags=["Проекты"])
    def update(project_id: int, body: ProjectUpdate, owner_id: Owner) -> Project:
        return update_project(db_path, project_id, **body.model_dump(exclude_unset=True), owner_id=owner_id)

    @app.delete("/projects/{project_id}", status_code=204, tags=["Проекты"])
    def delete(project_id: int, owner_id: Owner) -> Response:
        delete_project(db_path, project_id, owner_id=owner_id, storage_dir=storage_dir)
        return Response(status_code=204)

    @app.post("/projects/{project_id}/documents", status_code=201, tags=["Материалы"])
    def upload(project_id: int, file: Annotated[UploadFile, File()], owner_id: Owner) -> Document:
        return upload_document(
            db_path, storage_dir, project_id, file.filename or "", file.file, owner_id=owner_id
        )

    @app.get("/projects/{project_id}/documents", tags=["Материалы"])
    def documents(project_id: int, owner_id: Owner) -> list[Document]:
        return list_documents(db_path, project_id, owner_id=owner_id)

    @app.get("/projects/{project_id}/chunks", tags=["Материалы"])
    def chunks(project_id: int, owner_id: Owner) -> list[DocumentChunk]:
        return list_project_chunks(db_path, project_id, owner_id=owner_id)

    app.include_router(learning_router(db_path, current_owner, provider or OpenRouter()))

    return app


app = create_app()
