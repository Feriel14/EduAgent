"""Router HTML — planning hebdomadaire de révision (élève uniquement).

L'élève peut ajouter ses propres créneaux, ou demander une suggestion IA
qui répartit un budget de temps sur ses points faibles réels
(`student.recommendations.suggest_study_plan`, fonction pure,
déterministe — voir ce module pour le principe de conception).
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from api.auth import get_student_id_from_cookie
from api.web_router import _topic_label
from enseignant.agent1 import build_student_detail
from infrastructure.auth_repository import get_student
from infrastructure.db import session_scope
from infrastructure.repositories import SqlAlchemyStudentMasteryRepository
from infrastructure.task_repository import (
    clear_ai_study_blocks,
    create_study_block,
    delete_study_block,
    list_study_blocks_for_student,
)
from student.recommendations import suggest_study_plan, suggest_study_plan_note

router = APIRouter()

_TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
templates.env.globals["topic_label"] = _topic_label

_DAY_LABELS_FR = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")


def _format_time(minute_of_day: int) -> str:
    return f"{minute_of_day // 60:02d}h{minute_of_day % 60:02d}"


templates.env.globals["day_label"] = lambda d: _DAY_LABELS_FR[d] if 0 <= d <= 6 else "?"
templates.env.globals["format_time"] = _format_time


@router.get("/eleve/planning", response_class=HTMLResponse, tags=["web"])
async def web_student_planner(request: Request) -> HTMLResponse:
    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    async with session_scope() as session:
        student = await get_student(session, student_id)
        if student is None:
            return RedirectResponse(url="/eleve/connexion", status_code=303)
        blocks = await list_study_blocks_for_student(session, student_id)

    ai_topics = [b.topic for b in blocks if b.source == "ai" and b.topic]
    note = await suggest_study_plan_note(ai_topics) if ai_topics else None

    return templates.TemplateResponse(
        request,
        "student_planner.html",
        {"display_alias": student.display_alias, "blocks": blocks, "days": range(7), "ai_note": note, "role": "student", "active_nav": "planner", "student": student},
    )


@router.post("/eleve/planning/blocs", tags=["web"])
async def web_student_add_block(
    request: Request,
    day_of_week: int = Form(...),
    start_hour: int = Form(...),
    start_minute_part: int = Form(0),
    duration_minutes: int = Form(20),
) -> RedirectResponse:
    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    start_minute = max(0, min(23, start_hour)) * 60 + max(0, min(59, start_minute_part))
    duration = max(5, min(240, duration_minutes))
    day = max(0, min(6, day_of_week))

    async with session_scope() as session:
        await create_study_block(
            session,
            student_id=student_id,
            day_of_week=day,
            start_minute=start_minute,
            duration_minutes=duration,
            source="student",
        )

    return RedirectResponse(url="/eleve/planning", status_code=303)


@router.post("/eleve/planning/blocs/{block_id}/supprimer", tags=["web"])
async def web_student_delete_block(request: Request, block_id: str) -> RedirectResponse:
    from uuid import UUID

    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    async with session_scope() as session:
        # Le repository ne vérifie pas la propriété par défaut ; on la
        # garantit ici en listant d'abord les blocs de l'élève courant.
        blocks = await list_study_blocks_for_student(session, student_id)
        if any(str(b.block_id) == block_id for b in blocks):
            await delete_study_block(session, UUID(block_id))

    return RedirectResponse(url="/eleve/planning", status_code=303)


@router.post("/eleve/planning/ia", tags=["web"])
async def web_student_generate_ai_plan(request: Request) -> RedirectResponse:
    """Génère une suggestion de répartition du temps basée sur les points
    faibles réels de l'élève, en remplaçant les précédentes suggestions
    IA (pas les créneaux ajoutés manuellement par l'élève)."""
    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    async with session_scope() as session:
        repository = SqlAlchemyStudentMasteryRepository(session)
        detail = await build_student_detail(student_id, repository=repository)
        weaknesses = detail.weaknesses if detail is not None else []

        await clear_ai_study_blocks(session, student_id)
        suggested_blocks = suggest_study_plan(weaknesses)
        for block in suggested_blocks:
            await create_study_block(
                session,
                student_id=student_id,
                day_of_week=block.day_of_week,
                start_minute=block.start_minute,
                duration_minutes=block.duration_minutes,
                topic=block.topic,
                source="ai",
            )

    return RedirectResponse(url="/eleve/planning", status_code=303)
