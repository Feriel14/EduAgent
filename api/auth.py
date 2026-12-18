"""Dépendances FastAPI pour l'authentification par cookie de session.

Deux espaces de session strictement séparés (élève / enseignant) : un
jeton émis pour un rôle n'est jamais accepté sur les routes de l'autre
rôle, même s'il est structurellement valide (vérifié via le champ `role`
du JWT, voir `core.security.decode_session_token`).
"""

from __future__ import annotations

from uuid import UUID

from fastapi import Request

from core.config import SETTINGS
from core.security import decode_session_token


def get_student_id_from_cookie(request: Request) -> UUID | None:
    """Extrait et valide le `student_id` du cookie de session élève."""
    token = request.cookies.get(SETTINGS.STUDENT_SESSION_COOKIE_NAME)
    if not token:
        return None
    decoded = decode_session_token(token)
    if decoded is None:
        return None
    subject, role = decoded
    if role != "student":
        return None
    return subject


def get_teacher_id_from_cookie(request: Request) -> UUID | None:
    """Extrait et valide le `teacher_id` du cookie de session enseignant."""
    token = request.cookies.get(SETTINGS.TEACHER_SESSION_COOKIE_NAME)
    if not token:
        return None
    decoded = decode_session_token(token)
    if decoded is None:
        return None
    subject, role = decoded
    if role != "teacher":
        return None
    return subject
