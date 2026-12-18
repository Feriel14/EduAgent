"""Router HTML — devoirs/tâches (à faire), élève + enseignant.

Deux surfaces sur les mêmes données (table `tasks`) :
  - Enseignant : ajoute des devoirs manuellement à un élève de ses
    classes, ou génère des suggestions IA basées sur les points faibles
    réels de l'élève (`student.recommendations.suggest_homework_tasks`).
  - Élève : voit tous ses devoirs (créés par l'enseignant, par l'IA, ou
    par lui-même), peut ajouter les siens, et les cocher comme terminés.

Toutes les routes enseignant vérifient que l'élève cible appartient bien
à une classe de l'enseignant connecté (même garde-fou que
`api/web_router.py`).
"""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from api.auth import get_student_id_from_cookie
from api.web_router import _require_teacher, _topic_label
from enseignant.agent1 import build_student_detail
from infrastructure.auth_repository import get_student, student_belongs_to_teacher
from infrastructure.db import session_scope
from infrastructure.repositories import SqlAlchemyStudentMasteryRepository
from infrastructure.task_repository import (
    create_task,
    delete_task,
    get_task,
    list_tasks_for_student,
    set_task_completed,
)
from student.recommendations import suggest_homework_tasks

router = APIRouter()

_TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
templates.env.globals["topic_label"] = _topic_label


# --------------------------------------------------------------------------
# Enseignant
# --------------------------------------------------------------------------


@router.get("/enseignant/eleve/{student_id}/taches", response_class=HTMLResponse, tags=["web"])
async def web_teacher_student_tasks(request: Request, student_id: str) -> HTMLResponse:
    """Liste des devoirs d'un élève, vue enseignant, avec formulaire d'ajout."""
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

        student = await get_student(session, parsed_student_id)
        tasks = await list_tasks_for_student(session, parsed_student_id)

    return templates.TemplateResponse(
        request,
        "teacher_student_tasks.html",
        {"teacher": teacher, "student": student, "tasks": tasks, "role": "teacher", "active_nav": "students"},
    )


@router.post("/enseignant/eleve/{student_id}/taches", tags=["web"])
async def web_teacher_add_task(
    request: Request,
    student_id: str,
    title: str = Form(...),
    description: str = Form(""),
) -> RedirectResponse:
    """Ajout manuel d'un devoir par l'enseignant."""
    teacher = await _require_teacher(request)
    if isinstance(teacher, RedirectResponse):
        return teacher

    parsed_student_id = UUID(student_id)
    async with session_scope() as session:
        if not await student_belongs_to_teacher(
            session, student_id=parsed_student_id, teacher_id=teacher.teacher_id
        ):
            return RedirectResponse(url="/enseignant", status_code=303)

        await create_task(
            session,
            student_id=parsed_student_id,
            source="teacher",
            title=title,
            description=description or None,
            created_by_teacher_id=teacher.teacher_id,
        )

    return RedirectResponse(url=f"/enseignant/eleve/{student_id}/taches", status_code=303)


@router.post("/enseignant/eleve/{student_id}/taches/ia", tags=["web"])
async def web_teacher_generate_ai_tasks(request: Request, student_id: str) -> RedirectResponse:
    """Génère jusqu'à 3 suggestions de devoirs à partir des points faibles
    réels de l'élève (Agent1) et les ajoute directement (l'enseignant peut
    ensuite les supprimer s'il ne les souhaite pas — pas d'étape de
    validation séparée, pour rester simple)."""
    teacher = await _require_teacher(request)
    if isinstance(teacher, RedirectResponse):
        return teacher

    parsed_student_id = UUID(student_id)
    async with session_scope() as session:
        if not await student_belongs_to_teacher(
            session, student_id=parsed_student_id, teacher_id=teacher.teacher_id
        ):
            return RedirectResponse(url="/enseignant", status_code=303)

        repository = SqlAlchemyStudentMasteryRepository(session)
        detail = await build_student_detail(parsed_student_id, repository=repository)
        weaknesses = detail.weaknesses if detail is not None else []

        suggestions = await suggest_homework_tasks(weaknesses)
        for suggestion in suggestions:
            await create_task(
                session,
                student_id=parsed_student_id,
                source="ai",
                title=suggestion.title,
                description=suggestion.description,
                topic=suggestion.topic,
                created_by_teacher_id=teacher.teacher_id,
            )

    return RedirectResponse(url=f"/enseignant/eleve/{student_id}/taches", status_code=303)


@router.post("/enseignant/taches/{task_id}/supprimer", tags=["web"])
async def web_teacher_delete_task(request: Request, task_id: str) -> RedirectResponse:
    teacher = await _require_teacher(request)
    if isinstance(teacher, RedirectResponse):
        return teacher

    parsed_task_id = UUID(task_id)
    async with session_scope() as session:
        task = await get_task(session, parsed_task_id)
        if task is None:
            return RedirectResponse(url="/enseignant", status_code=303)
        if not await student_belongs_to_teacher(
            session, student_id=task.student_id, teacher_id=teacher.teacher_id
        ):
            return RedirectResponse(url="/enseignant", status_code=303)
        student_id = task.student_id
        await delete_task(session, parsed_task_id)

    return RedirectResponse(url=f"/enseignant/eleve/{student_id}/taches", status_code=303)


# --------------------------------------------------------------------------
# Élève
# --------------------------------------------------------------------------


@router.get("/eleve/taches", response_class=HTMLResponse, tags=["web"])
async def web_student_tasks(request: Request) -> HTMLResponse:
    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    async with session_scope() as session:
        student = await get_student(session, student_id)
        if student is None:
            response = RedirectResponse(url="/eleve/connexion", status_code=303)
            return response
        tasks = await list_tasks_for_student(session, student_id)

    return templates.TemplateResponse(
        request, "student_tasks.html", {"display_alias": student.display_alias, "tasks": tasks, "role": "student", "active_nav": "tasks", "student": student}
    )


@router.post("/eleve/taches", tags=["web"])
async def web_student_add_task(
    request: Request, title: str = Form(...), description: str = Form("")
) -> RedirectResponse:
    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    async with session_scope() as session:
        await create_task(
            session, student_id=student_id, source="student", title=title, description=description or None
        )

    return RedirectResponse(url="/eleve/taches", status_code=303)


@router.post("/eleve/taches/{task_id}/terminer", tags=["web"])
async def web_student_toggle_task(request: Request, task_id: str) -> RedirectResponse:
    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    parsed_task_id = UUID(task_id)
    async with session_scope() as session:
        task = await get_task(session, parsed_task_id)
        if task is None or task.student_id != student_id:
            return RedirectResponse(url="/eleve/taches", status_code=303)
        await set_task_completed(session, parsed_task_id, is_completed=not task.is_completed)

    return RedirectResponse(url="/eleve/taches", status_code=303)
