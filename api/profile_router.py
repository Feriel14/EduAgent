"""Router HTML — profils élève et enseignant (informations + photo)."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from api.auth import get_student_id_from_cookie
from api.avatar_upload import save_avatar
from api.web_router import _require_teacher, _topic_label
from core.curriculum import all_topic_labels
from core.exceptions import ValidationException
from infrastructure.auth_repository import get_student
from infrastructure.db import session_scope
from infrastructure.task_repository import (
    update_student_avatar,
    update_student_profile,
    update_teacher_avatar,
    update_teacher_profile,
)

router = APIRouter()

_TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
templates.env.globals["topic_label"] = _topic_label


@router.get("/enseignant/profil", response_class=HTMLResponse, tags=["web"])
async def web_teacher_profile(request: Request, error: str | None = None) -> HTMLResponse:
    teacher = await _require_teacher(request)
    if isinstance(teacher, RedirectResponse):
        return teacher
    return templates.TemplateResponse(request, "teacher_profile.html", {"teacher": teacher, "error": error, "role": "teacher", "active_nav": "profile"})


@router.post("/enseignant/profil", tags=["web"])
async def web_teacher_profile_update(
    request: Request,
    display_name: str = Form(...),
    school_name: str = Form(""),
    bio: str = Form(""),
) -> RedirectResponse:
    teacher = await _require_teacher(request)
    if isinstance(teacher, RedirectResponse):
        return teacher

    async with session_scope() as session:
        await update_teacher_profile(
            session,
            teacher.teacher_id,
            display_name=display_name,
            school_name=school_name or None,
            bio=bio or None,
        )
    return RedirectResponse(url="/enseignant/profil", status_code=303)


@router.post("/enseignant/profil/photo", tags=["web"])
async def web_teacher_avatar_update(request: Request, avatar: UploadFile) -> RedirectResponse:
    teacher = await _require_teacher(request)
    if isinstance(teacher, RedirectResponse):
        return teacher

    try:
        path = await save_avatar(avatar, role="teachers", owner_id=teacher.teacher_id)
    except ValidationException as exc:
        from urllib.parse import quote

        return RedirectResponse(url=f"/enseignant/profil?error={quote(str(exc))}", status_code=303)

    async with session_scope() as session:
        await update_teacher_avatar(session, teacher.teacher_id, avatar_path=path)
    return RedirectResponse(url="/enseignant/profil", status_code=303)


@router.get("/eleve/profil", response_class=HTMLResponse, tags=["web"])
async def web_student_profile(request: Request, error: str | None = None) -> HTMLResponse:
    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    async with session_scope() as session:
        student = await get_student(session, student_id)
    if student is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    return templates.TemplateResponse(
        request,
        "student_profile.html",
        {
            "student": student,
            "error": error,
            "role": "student",
            "active_nav": "profile",
            "topic_labels": all_topic_labels(),
        },
    )


@router.post("/eleve/profil", tags=["web"])
async def web_student_profile_update(
    request: Request, display_alias: str = Form(...), favorite_topic: str = Form("")
) -> RedirectResponse:
    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    async with session_scope() as session:
        await update_student_profile(
            session, student_id, display_alias=display_alias, favorite_topic=favorite_topic or None
        )
    return RedirectResponse(url="/eleve/profil", status_code=303)


@router.post("/eleve/profil/photo", tags=["web"])
async def web_student_avatar_update(request: Request, avatar: UploadFile) -> RedirectResponse:
    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        return RedirectResponse(url="/eleve/connexion", status_code=303)

    try:
        path = await save_avatar(avatar, role="students", owner_id=student_id)
    except ValidationException as exc:
        from urllib.parse import quote

        return RedirectResponse(url=f"/eleve/profil?error={quote(str(exc))}", status_code=303)

    async with session_scope() as session:
        await update_student_avatar(session, student_id, avatar_path=path)
    return RedirectResponse(url="/eleve/profil", status_code=303)
