"""Schémas Pydantic — tâches (devoirs), créneaux de planning, profils.

Domaine partagé élève/enseignant (une tâche ou un profil n'appartient
pas exclusivement à l'un ou l'autre au sens de la séparation stricte
`student/` vs `enseignant/`) : ce module vit sous `core/` pour rester
neutre, à l'image de `core.state`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

TaskSource = Literal["teacher", "student", "ai"]


class TaskCreate(BaseModel):
    """Requête de création manuelle d'une tâche (enseignant ou élève)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=200)
    description: str | None = Field(None, max_length=500)
    topic: str | None = None


class TaskOut(BaseModel):
    """Représentation d'une tâche pour l'API/les templates."""

    model_config = ConfigDict(strict=True)

    task_id: UUID
    student_id: UUID
    source: TaskSource
    title: str
    description: str | None
    topic: str | None
    is_completed: bool
    created_at: datetime
    completed_at: datetime | None


class StudyBlockCreate(BaseModel):
    """Requête de création d'un créneau de planning hebdomadaire."""

    model_config = ConfigDict(extra="forbid")

    day_of_week: int = Field(..., ge=0, le=6)
    start_minute: int = Field(..., ge=0, le=1439)
    duration_minutes: int = Field(..., ge=5, le=240)
    topic: str | None = None


class StudyBlockOut(BaseModel):
    """Représentation d'un créneau pour l'API/les templates."""

    model_config = ConfigDict(strict=True)

    block_id: UUID
    day_of_week: int
    start_minute: int
    duration_minutes: int
    topic: str | None
    source: Literal["student", "ai"]


class TeacherProfileUpdate(BaseModel):
    """Requête de mise à jour du profil enseignant (hors avatar, géré séparément)."""

    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(..., min_length=1, max_length=100)
    school_name: str | None = Field(None, max_length=150)
    bio: str | None = Field(None, max_length=300)


class StudentProfileUpdate(BaseModel):
    """Requête de mise à jour du profil élève (hors avatar, géré séparément).

    Volontairement minimal — pas de champ "vrai nom" ni "email personnel" :
    seul `display_alias` (déjà un pseudonyme) et un centre d'intérêt
    pédagogique sont éditables, cohérent avec le principe "pas de PII"
    du reste de l'application (section 7.3)."""

    model_config = ConfigDict(extra="forbid")

    display_alias: str = Field(..., min_length=1, max_length=50)
    favorite_topic: str | None = None
