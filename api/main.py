"""FastAPI app + lifespan + CORS + routers.

Point d'entrée unique de l'API EduAgent. Aucune logique métier : ce
module ne fait que composer l'application (section 11.1).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from api.auth_router import router as auth_router
from api.planner_router import router as planner_router
from api.profile_router import router as profile_router
from api.tasks_router import router as tasks_router
from api.web_router import router as web_router
from core.config import SETTINGS
from enseignant.router import router as teacher_router
from infrastructure.db import init_models
from student.router import router as student_router

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.templating import Jinja2Templates
from pathlib import Path

app = FastAPI()

# Chemin absolu vers le dossier templates
BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"

# Monte les fichiers statiques (images, CSS, JS)
app.mount("/static", StaticFiles(directory=str(TEMPLATES_DIR)), name="static")

# Templates Jinja2
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

# Vos routes existantes...
@app.get("/")
async def home(request):
    return templates.TemplateResponse("index.html", {"request": request})

# etc.

_STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Cycle de vie de l'application : init DB au démarrage (dev only)."""
    if SETTINGS.ENV == "development":
        await init_models()
    yield


def create_app() -> FastAPI:
    """Factory de l'application FastAPI (facilite les tests avec overrides)."""
    app = FastAPI(
        title=SETTINGS.APP_NAME,
        description=(
            "Plateforme d'IA agentique adaptative et explicable pour le tutorat "
            "intelligent en mathématiques (MVP grades 3-4, arithmétique)."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000"] if SETTINGS.ENV == "development" else [],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["*"],
    )

    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

    app.include_router(teacher_router)
    app.include_router(student_router)
    # web_router/auth_router/tasks_router/planner_router/profile_router en
    # dernier : leurs routes HTML (ex: "/") ne doivent jamais masquer les
    # routes JSON /student/* et /teacher/* déclarées ci-dessus.
    app.include_router(auth_router)
    app.include_router(tasks_router)
    app.include_router(planner_router)
    app.include_router(profile_router)
    app.include_router(web_router)

    @app.get("/health", tags=["ops"])
    async def health() -> dict[str, str]:
        """Endpoint de liveness pour orchestrateurs (Docker/K8s)."""
        return {"status": "ok", "app": SETTINGS.APP_NAME}

    return app


app = create_app()
