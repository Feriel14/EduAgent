"""Router HTML — inscription, connexion, déconnexion (élève + enseignant).

Toute la logique d'authentification passe par
`infrastructure.auth_repository` (hachage bcrypt, join codes) et
`core.security` (JWT de session). Ce router ne fait que valider les
formulaires et poser/effacer les cookies httpOnly.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from core.config import SETTINGS
from core.security import create_session_token
from infrastructure.auth_repository import (
    DuplicateEmailError,
    DuplicateUsernameError,
    InvalidJoinCodeError,
    authenticate_student,
    authenticate_teacher,
    create_class,
    create_student,
    create_teacher,
)
from infrastructure.db import session_scope

router = APIRouter()

_TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

_MIN_PASSWORD_LENGTH = 8


def _set_session_cookie(response: RedirectResponse, *, cookie_name: str, token: str) -> None:
    response.set_cookie(
        key=cookie_name,
        value=token,
        max_age=SETTINGS.SESSION_COOKIE_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=SETTINGS.ENV != "development",
    )


# --------------------------------------------------------------------------
# Élève — inscription
# --------------------------------------------------------------------------


@router.get("/eleve/inscription", response_class=HTMLResponse, tags=["web-auth"])
async def student_signup_form(request: Request, error: str | None = None) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "student_signup.html", {"error": error, "values": {}}
    )


@router.post("/eleve/inscription", response_class=HTMLResponse, tags=["web-auth"])
async def student_signup_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    display_alias: str = Form(...),
    join_code: str = Form(...),
) -> HTMLResponse:
    values = {"username": username, "display_alias": display_alias, "join_code": join_code}

    if len(password) < _MIN_PASSWORD_LENGTH:
        return templates.TemplateResponse(
            request,
            "student_signup.html",
            {"error": f"Le mot de passe doit contenir au moins {_MIN_PASSWORD_LENGTH} caractères.", "values": values},
        )

    try:
        async with session_scope() as session:
            student = await create_student(
                session,
                username=username,
                password=password,
                display_alias=display_alias,
                join_code=join_code,
            )
            student_id = student.student_id
    except InvalidJoinCodeError:
        return templates.TemplateResponse(
            request,
            "student_signup.html",
            {"error": "Code de classe invalide. Vérifie-le auprès de ton enseignant·e.", "values": values},
        )
    except DuplicateUsernameError:
        return templates.TemplateResponse(
            request,
            "student_signup.html",
            {"error": "Ce nom d'utilisateur est déjà pris, essaie-en un autre.", "values": values},
        )

    token = create_session_token(subject=student_id, role="student")
    response = RedirectResponse(url="/eleve", status_code=303)
    _set_session_cookie(response, cookie_name=SETTINGS.STUDENT_SESSION_COOKIE_NAME, token=token)
    return response


# --------------------------------------------------------------------------
# Élève — connexion / déconnexion
# --------------------------------------------------------------------------


@router.get("/eleve/connexion", response_class=HTMLResponse, tags=["web-auth"])
async def student_login_form(request: Request, error: str | None = None) -> HTMLResponse:
    return templates.TemplateResponse(request, "student_login.html", {"error": error})


@router.post("/eleve/connexion", response_class=HTMLResponse, tags=["web-auth"])
async def student_login_submit(
    request: Request, username: str = Form(...), password: str = Form(...)
) -> HTMLResponse:
    async with session_scope() as session:
        student = await authenticate_student(session, username=username, password=password)

    if student is None:
        return templates.TemplateResponse(
            request,
            "student_login.html",
            {"error": "Nom d'utilisateur ou mot de passe incorrect."},
        )

    token = create_session_token(subject=student.student_id, role="student")
    response = RedirectResponse(url="/eleve", status_code=303)
    _set_session_cookie(response, cookie_name=SETTINGS.STUDENT_SESSION_COOKIE_NAME, token=token)
    return response


@router.get("/eleve/deconnexion", tags=["web-auth"])
async def student_logout() -> RedirectResponse:
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie(SETTINGS.STUDENT_SESSION_COOKIE_NAME)
    return response


# --------------------------------------------------------------------------
# Enseignant — inscription
# --------------------------------------------------------------------------


@router.get("/enseignant/inscription", response_class=HTMLResponse, tags=["web-auth"])
async def teacher_signup_form(request: Request, error: str | None = None) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "teacher_signup.html", {"error": error, "values": {}}
    )


@router.post("/enseignant/inscription", response_class=HTMLResponse, tags=["web-auth"])
async def teacher_signup_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    display_name: str = Form(...),
) -> HTMLResponse:
    values = {"email": email, "display_name": display_name}

    if len(password) < _MIN_PASSWORD_LENGTH:
        return templates.TemplateResponse(
            request,
            "teacher_signup.html",
            {"error": f"Le mot de passe doit contenir au moins {_MIN_PASSWORD_LENGTH} caractères.", "values": values},
        )

    try:
        async with session_scope() as session:
            teacher = await create_teacher(session, email=email, password=password, display_name=display_name)
            teacher_id = teacher.teacher_id
    except DuplicateEmailError:
        return templates.TemplateResponse(
            request,
            "teacher_signup.html",
            {"error": "Un compte existe déjà avec cet email.", "values": values},
        )

    token = create_session_token(subject=teacher_id, role="teacher")
    response = RedirectResponse(url="/enseignant", status_code=303)
    _set_session_cookie(response, cookie_name=SETTINGS.TEACHER_SESSION_COOKIE_NAME, token=token)
    return response


# --------------------------------------------------------------------------
# Enseignant — connexion / déconnexion
# --------------------------------------------------------------------------


@router.get("/enseignant/connexion", response_class=HTMLResponse, tags=["web-auth"])
async def teacher_login_form(request: Request, error: str | None = None) -> HTMLResponse:
    return templates.TemplateResponse(request, "teacher_login.html", {"error": error})


@router.post("/enseignant/connexion", response_class=HTMLResponse, tags=["web-auth"])
async def teacher_login_submit(
    request: Request, email: str = Form(...), password: str = Form(...)
) -> HTMLResponse:
    async with session_scope() as session:
        teacher = await authenticate_teacher(session, email=email, password=password)

    if teacher is None:
        return templates.TemplateResponse(
            request, "teacher_login.html", {"error": "Email ou mot de passe incorrect."}
        )

    token = create_session_token(subject=teacher.teacher_id, role="teacher")
    response = RedirectResponse(url="/enseignant", status_code=303)
    _set_session_cookie(response, cookie_name=SETTINGS.TEACHER_SESSION_COOKIE_NAME, token=token)
    return response


@router.get("/enseignant/deconnexion", tags=["web-auth"])
async def teacher_logout() -> RedirectResponse:
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie(SETTINGS.TEACHER_SESSION_COOKIE_NAME)
    return response


# --------------------------------------------------------------------------
# Enseignant — création de classe (nécessite une session active)
# --------------------------------------------------------------------------


@router.post("/enseignant/classes", tags=["web-auth"])
async def teacher_create_class(
    request: Request, name: str = Form(...), grade_level: int = Form(...)
) -> RedirectResponse:
    from api.auth import get_teacher_id_from_cookie

    teacher_id = get_teacher_id_from_cookie(request)
    if teacher_id is None:
        return RedirectResponse(url="/enseignant/connexion", status_code=303)

    async with session_scope() as session:
        await create_class(session, teacher_id=teacher_id, name=name, grade_level=grade_level)

    return RedirectResponse(url="/enseignant", status_code=303)
