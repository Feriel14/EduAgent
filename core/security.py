"""Sécurité — hachage de mot de passe (bcrypt direct) et jetons de session
(JWT, section 7.3).

Utilise `bcrypt` directement plutôt que `passlib[bcrypt]` : la
combinaison passlib 1.7.4 (non maintenu) + bcrypt >= 4.1 est connue pour
lever une `ValueError` interne lors de la détection de version au premier
hash (bug de compatibilité, pas une erreur d'utilisation). `bcrypt` seul
est activement maintenu et suffit entièrement à nos besoins (hash +
vérification), sans la couche d'abstraction multi-algorithme de passlib
que ce projet n'utilise pas.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal, TypedDict
from uuid import UUID

import bcrypt
from jose import JWTError, jwt

from core.config import SETTINGS

_BCRYPT_MAX_BYTES = 72  # limite intrinsèque de l'algorithme bcrypt


def hash_password(plain_password: str) -> str:
    """Hache un mot de passe en clair avec bcrypt (sel aléatoire inclus).

    Tronque défensivement à 72 octets (limite bcrypt) plutôt que de
    laisser l'appelant découvrir une `ValueError` obscure en production.
    """
    encoded = plain_password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
    hashed = bcrypt.hashpw(encoded, bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Vérifie un mot de passe en clair contre son hash bcrypt stocké."""
    encoded = plain_password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
    try:
        return bcrypt.checkpw(encoded, hashed_password.encode("utf-8"))
    except ValueError:
        # Hash stocké malformé (jamais censé arriver) : échec sûr plutôt
        # que de laisser remonter une exception qui pourrait fuiter des
        # détails internes.
        return False


Role = Literal["student", "teacher"]


class SessionPayload(TypedDict):
    sub: str  # UUID (student_id ou teacher_id) en string
    role: Role
    exp: datetime


def create_session_token(*, subject: UUID, role: Role) -> str:
    """Crée un JWT de session signé, destiné à être stocké en cookie httpOnly.

    Args:
        subject: `student_id` ou `teacher_id` selon `role`.
        role: Distingue les deux espaces de session — un jeton élève ne
            doit jamais être accepté sur une route enseignante et
            inversement (vérifié par les dépendances `get_current_student`
            / `get_current_teacher`, voir `api/auth.py`).

    Returns:
        Le JWT encodé (HS256, `SETTINGS.JWT_SECRET_KEY`).
    """
    expire = datetime.now(UTC) + timedelta(seconds=SETTINGS.SESSION_COOKIE_MAX_AGE_SECONDS)
    payload = {"sub": str(subject), "role": role, "exp": expire}
    return jwt.encode(payload, SETTINGS.JWT_SECRET_KEY, algorithm=SETTINGS.JWT_ALGORITHM)


def decode_session_token(token: str) -> tuple[UUID, Role] | None:
    """Décode et valide un JWT de session.

    Returns:
        `(subject_uuid, role)` si le jeton est valide et non expiré,
        sinon `None` (jamais d'exception propagée vers l'appelant — un
        jeton invalide doit simplement être traité comme "non connecté").
    """
    try:
        payload = jwt.decode(token, SETTINGS.JWT_SECRET_KEY, algorithms=[SETTINGS.JWT_ALGORITHM])
        return UUID(payload["sub"]), payload["role"]
    except (JWTError, KeyError, ValueError):
        return None
