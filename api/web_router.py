"""Router HTML — pages server-rendered via Jinja2.

Ce router ne duplique AUCUNE logique métier : il appelle exactement les
mêmes fonctions d'agent (`enseignant.agent1`, `enseignant.agent2`) que
`enseignant/router.py` (l'API JSON), et se contente de les projeter dans
un template. Le domaine élève reste piloté côté client (`student.js`)
car le tutorat est une conversation vivante ; le domaine enseignant est
en revanche entièrement server-rendered.

Toutes les pages élève et enseignant sont protégées par cookie de session
(`api.auth`). Les pages enseignant vérifient en plus que la classe/l'élève
consulté appartient bien à l'enseignant connecté
(`infrastructure.auth_repository.class_belongs_to_teacher` /
`student_belongs_to_teacher`) — sans quoi n'importe quel enseignant
connecté pourrait consulter les données de n'importe quelle classe en
devinant un UUID.
"""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from api.auth import get_student_id_from_cookie, get_teacher_id_from_cookie
from core.config import SETTINGS
from core.curriculum import all_topic_labels
from core.curriculum import topic_label as _curriculum_topic_label
from enseignant.agent1 import build_class_dashboard, build_student_detail, build_teacher_overview
from enseignant.agent2 import build_class_recommendations
from enseignant.schemas import ClassDashboard
from infrastructure.auth_repository import (
    class_belongs_to_teacher,
    get_student,
    list_classes_for_teacher,
    student_belongs_to_teacher,
)
from infrastructure.db import session_scope
from infrastructure.models import Teacher
from infrastructure.repositories import SqlAlchemyStudentMasteryRepository

router = APIRouter()

_TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))


def _topic_label(topic: str) -> str:
    """Délègue à `core.curriculum` — SEULE source de vérité des libellés."""
    return _curriculum_topic_label(topic)


def _mastery_class(p_known: float) -> str:
    if p_known >= 0.7:
        return "mastery-fill--high"
    if p_known >= SETTINGS.AT_RISK_MASTERY_THRESHOLD:
        return "mastery-fill--mid"
    return "mastery-fill--low"


def _heat_color(p_known: float) -> str:
    if p_known >= 0.7:
        return "#059669"
    if p_known >= SETTINGS.AT_RISK_MASTERY_THRESHOLD:
        return "#d97706"
    return "#dc2626"


templates.env.globals["topic_label"] = _topic_label
templates.env.globals["mastery_class"] = _mastery_class
templates.env.globals["heat_color"] = _heat_color


@router.get("/", response_class=HTMLResponse, tags=["web"])
async def web_index(request: Request) -> HTMLResponse:
    """Page d'accueil — sélecteur de rôle (élève / enseignant)."""
    return templates.TemplateResponse(request, "index.html", {})


# --------------------------------------------------------------------------
# Élève
# --------------------------------------------------------------------------


@router.get("/eleve", response_class=HTMLResponse, tags=["web"])
async def web_student(request: Request) -> HTMLResponse:
    """Espace élève — nécessite une session active."""
    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    async with session_scope() as session:
        student = await get_student(session, student_id)

    if student is None:
        # Cookie valide mais compte supprimé : on force une reconnexion propre.
        response = RedirectResponse(url="/eleve/connexion", status_code=303)
        response.delete_cookie(SETTINGS.STUDENT_SESSION_COOKIE_NAME)
        return response

    return templates.TemplateResponse(
        request,
        "student.html",
        {
            "api_base": "",
            "display_alias": student.display_alias,
            "topic_labels_json": json.dumps(all_topic_labels(), ensure_ascii=False),
            "role": "student",
            "active_nav": "tutor",
            "student": student,
        },
    )


# --------------------------------------------------------------------------
# Enseignant
# --------------------------------------------------------------------------


async def _require_teacher(request: Request) -> Teacher | RedirectResponse:
    """Retourne l'enseignant connecté, ou une redirection vers /enseignant/connexion."""
    teacher_id = get_teacher_id_from_cookie(request)
    if teacher_id is None:
        return RedirectResponse(url="/enseignant/connexion", status_code=303)

    async with session_scope() as session:
        result = await session.get(Teacher, teacher_id)
        if result is None:
            return RedirectResponse(url="/enseignant/connexion", status_code=303)
        _ = result.display_name, result.email  # force le chargement avant fermeture de session
        return result


@router.get("/enseignant", response_class=HTMLResponse, tags=["web"])
async def web_teacher_home(request: Request) -> HTMLResponse:
    """Page d'accueil enseignant — liste des classes + création de classe."""
    teacher = await _require_teacher(request)
    if isinstance(teacher, RedirectResponse):
        return teacher

    async with session_scope() as session:
        classes = await list_classes_for_teacher(session, teacher.teacher_id)
        repository = SqlAlchemyStudentMasteryRepository(session)
        overview = await build_teacher_overview(
            teacher.teacher_id,
            classes=[(c.class_id, c.name, c.grade_level, c.join_code) for c in classes],
            repository=repository,
        )

    return templates.TemplateResponse(
        request,
        "teacher_home.html",
        {"teacher": teacher, "overview": overview, "role": "teacher", "active_nav": "classes"},
    )


@router.get("/enseignant/eleves", response_class=HTMLResponse, tags=["web"])
async def web_teacher_all_students(request: Request) -> HTMLResponse:
    """Vue transversale — tous les élèves de toutes les classes de l'enseignant."""
    teacher = await _require_teacher(request)
    if isinstance(teacher, RedirectResponse):
        return teacher

    async with session_scope() as session:
        classes = await list_classes_for_teacher(session, teacher.teacher_id)
        repository = SqlAlchemyStudentMasteryRepository(session)
        overview = await build_teacher_overview(
            teacher.teacher_id,
            classes=[(c.class_id, c.name, c.grade_level, c.join_code) for c in classes],
            repository=repository,
        )

    return templates.TemplateResponse(
        request,
        "teacher_all_students.html",
        {"teacher": teacher, "overview": overview, "role": "teacher", "active_nav": "students"},
    )


@router.get("/enseignant/classe/{class_id}", response_class=HTMLResponse, tags=["web"])
async def web_teacher_dashboard(request: Request, class_id: str) -> HTMLResponse:
    """Tableau de bord de classe server-rendered (Agent1)."""
    teacher = await _require_teacher(request)
    if isinstance(teacher, RedirectResponse):
        return teacher

    try:
        parsed_class_id = UUID(class_id)
    except ValueError:
        return RedirectResponse(url="/enseignant", status_code=303)

    async with session_scope() as session:
        if not await class_belongs_to_teacher(
            session, class_id=parsed_class_id, teacher_id=teacher.teacher_id
        ):
            return RedirectResponse(url="/enseignant", status_code=303)

        repository = SqlAlchemyStudentMasteryRepository(session)
        dashboard: ClassDashboard = await build_class_dashboard(
            parsed_class_id, repository=repository
        )

    return templates.TemplateResponse(
        request,
        "teacher_dashboard.html",
        {"dashboard": dashboard, "teacher": teacher, "role": "teacher", "active_nav": "classes"},
    )


@router.get(
    "/enseignant/classe/{class_id}/recommandations", response_class=HTMLResponse, tags=["web"]
)
async def web_teacher_recommendations(request: Request, class_id: str) -> HTMLResponse:
    """Recommandations individuelles + interventions de groupe (Agent2)."""
    teacher = await _require_teacher(request)
    if isinstance(teacher, RedirectResponse):
        return teacher

    try:
        parsed_class_id = UUID(class_id)
    except ValueError:
        return RedirectResponse(url="/enseignant", status_code=303)

    async with session_scope() as session:
        if not await class_belongs_to_teacher(
            session, class_id=parsed_class_id, teacher_id=teacher.teacher_id
        ):
            return RedirectResponse(url="/enseignant", status_code=303)

        repository = SqlAlchemyStudentMasteryRepository(session)
        dashboard = await build_class_dashboard(parsed_class_id, repository=repository)

        detailed_weaknesses: dict[UUID, list[str]] = {}
        for summary in dashboard.students:
            detail = await build_student_detail(summary.student_id, repository=repository)
            if detail is not None:
                detailed_weaknesses[summary.student_id] = detail.weaknesses

        recommendations = build_class_recommendations(
            parsed_class_id, dashboard=dashboard, detailed_weaknesses=detailed_weaknesses
        )

    return templates.TemplateResponse(
        request,
        "teacher_recommendations.html",
        {"recommendations": recommendations, "teacher": teacher, "role": "teacher", "active_nav": "classes"},
    )


@router.get("/enseignant/eleve/{student_id}", response_class=HTMLResponse, tags=["web"])
async def web_teacher_student_detail(request: Request, student_id: str) -> HTMLResponse:
    """Détail élève server-rendered, avec traçabilité XAI (Agent1)."""
    teacher = await _require_teacher(request)
    if isinstance(teacher, RedirectResponse):
        return teacher

    try:
        parsed_student_id = UUID(student_id)
    except ValueError:
        return RedirectResponse(url="/enseignant", status_code=303)

    async with session_scope() as session:
        if not await student_belongs_to_teacher(
            session, student_id=parsed_student_id, teacher_id=teacher.teacher_id
        ):
            return RedirectResponse(url="/enseignant", status_code=303)

        repository = SqlAlchemyStudentMasteryRepository(session)
        detail = await build_student_detail(parsed_student_id, repository=repository)

    if detail is None:
        return RedirectResponse(url="/enseignant", status_code=303)

    return templates.TemplateResponse(
        request,
        "teacher_student.html",
        {"detail": detail, "teacher": teacher, "student_id": student_id, "role": "teacher", "active_nav": "students"},
    )
