"""Adapter SQLAlchemy pour l'inscription/connexion élève et enseignant, et
la gestion des classes (join codes, agrégation cross-classe).

Comme `infrastructure.repositories`, ce module est le SEUL endroit où
SQLAlchemy rencontre la logique d'authentification — `api/auth.py` ne
connaît que ces fonctions, jamais les modèles ORM directement.
"""

from __future__ import annotations

import secrets
import string
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.security import hash_password, verify_password
from infrastructure.models import SchoolClass, Student, Teacher

_JOIN_CODE_ALPHABET = string.ascii_uppercase + string.digits
_JOIN_CODE_LENGTH = 8


def _generate_join_code() -> str:
    """Génère un code de classe court, lisible, non ambigu (majuscules+chiffres)."""
    return "".join(secrets.choice(_JOIN_CODE_ALPHABET) for _ in range(_JOIN_CODE_LENGTH))


class DuplicateEmailError(Exception):
    """Un compte enseignant existe déjà avec cet email."""


class DuplicateUsernameError(Exception):
    """Un compte élève existe déjà avec ce nom d'utilisateur."""


class InvalidJoinCodeError(Exception):
    """Le code de classe fourni ne correspond à aucune classe active."""


# --------------------------------------------------------------------------
# Enseignant
# --------------------------------------------------------------------------


async def create_teacher(
    session: AsyncSession, *, email: str, password: str, display_name: str
) -> Teacher:
    """Crée un compte enseignant. Lève `DuplicateEmailError` si l'email existe déjà."""
    existing = await get_teacher_by_email(session, email)
    if existing is not None:
        raise DuplicateEmailError(f"Un compte existe déjà pour '{email}'.")

    teacher = Teacher(
        email=email.strip().lower(), hashed_password=hash_password(password), display_name=display_name
    )
    session.add(teacher)
    await session.flush()
    return teacher


async def get_teacher_by_email(session: AsyncSession, email: str) -> Teacher | None:
    result = await session.execute(select(Teacher).where(Teacher.email == email.strip().lower()))
    return result.scalar_one_or_none()


async def authenticate_teacher(session: AsyncSession, *, email: str, password: str) -> Teacher | None:
    """Vérifie les identifiants enseignant. Retourne `None` si invalides
    (comparaison à temps constant via bcrypt, pas de fuite d'information
    sur l'existence du compte via le timing)."""
    teacher = await get_teacher_by_email(session, email)
    if teacher is None:
        # Exécute quand même un hash factice pour limiter les attaques par
        # timing révélant l'existence ou non du compte.
        hash_password(password)
        return None
    if not verify_password(password, teacher.hashed_password):
        return None
    return teacher


async def create_class(
    session: AsyncSession, *, teacher_id: UUID, name: str, grade_level: int
) -> SchoolClass:
    """Crée une nouvelle classe pour un enseignant, avec un join_code unique."""
    for _ in range(10):  # collision extrêmement improbable, mais on se protège
        code = _generate_join_code()
        existing = await get_class_by_join_code(session, code)
        if existing is None:
            break
    else:  # pragma: no cover — filet de sécurité théorique
        raise RuntimeError("Impossible de générer un join_code unique après 10 tentatives.")

    school_class = SchoolClass(
        teacher_id=teacher_id, name=name, grade_level=grade_level, join_code=code
    )
    session.add(school_class)
    await session.flush()
    return school_class


async def get_class_by_join_code(session: AsyncSession, join_code: str) -> SchoolClass | None:
    result = await session.execute(
        select(SchoolClass).where(SchoolClass.join_code == join_code.strip().upper())
    )
    return result.scalar_one_or_none()


async def get_class(session: AsyncSession, class_id: UUID) -> SchoolClass | None:
    return await session.get(SchoolClass, class_id)


async def list_classes_for_teacher(session: AsyncSession, teacher_id: UUID) -> list[SchoolClass]:
    result = await session.execute(
        select(SchoolClass)
        .where(SchoolClass.teacher_id == teacher_id)
        .order_by(SchoolClass.created_at)
    )
    return list(result.scalars().all())


async def class_belongs_to_teacher(session: AsyncSession, *, class_id: UUID, teacher_id: UUID) -> bool:
    """Vérifie l'autorisation avant d'exposer le tableau de bord d'une classe."""
    school_class = await get_class(session, class_id)
    return school_class is not None and school_class.teacher_id == teacher_id


async def student_belongs_to_teacher(
    session: AsyncSession, *, student_id: UUID, teacher_id: UUID
) -> bool:
    """Vérifie l'autorisation avant d'exposer le détail d'un élève."""
    student = await session.get(Student, student_id)
    if student is None:
        return False
    return await class_belongs_to_teacher(session, class_id=student.class_id, teacher_id=teacher_id)


# --------------------------------------------------------------------------
# Élève
# --------------------------------------------------------------------------


async def create_student(
    session: AsyncSession,
    *,
    username: str,
    password: str,
    display_alias: str,
    join_code: str,
) -> Student:
    """Inscrit un élève dans la classe correspondant à `join_code`.

    Raises:
        InvalidJoinCodeError: Si aucune classe ne correspond au code.
        DuplicateUsernameError: Si le nom d'utilisateur est déjà pris.
    """
    school_class = await get_class_by_join_code(session, join_code)
    if school_class is None:
        raise InvalidJoinCodeError(f"Aucune classe ne correspond au code '{join_code}'.")

    existing = await get_student_by_username(session, username)
    if existing is not None:
        raise DuplicateUsernameError(f"Le nom d'utilisateur '{username}' est déjà pris.")

    student = Student(
        class_id=school_class.class_id,
        grade_level=school_class.grade_level,
        display_alias=display_alias.strip(),
        username=username.strip().lower(),
        hashed_password=hash_password(password),
    )
    session.add(student)
    await session.flush()
    return student


async def get_student_by_username(session: AsyncSession, username: str) -> Student | None:
    result = await session.execute(select(Student).where(Student.username == username.strip().lower()))
    return result.scalar_one_or_none()


async def authenticate_student(session: AsyncSession, *, username: str, password: str) -> Student | None:
    """Vérifie les identifiants élève, symétrique à `authenticate_teacher`."""
    student = await get_student_by_username(session, username)
    if student is None:
        hash_password(password)
        return None
    if not verify_password(password, student.hashed_password):
        return None
    return student


async def get_student(session: AsyncSession, student_id: UUID) -> Student | None:
    return await session.get(Student, student_id)
