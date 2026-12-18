"""Schémas Pydantic v2 du domaine Enseignant.

Contrat: pas de PII exposée, données agrégées uniquement (section 5.2,
contrainte critique de l'Agent1 Dashboard).
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TopicMasterySummary(BaseModel):
    """Maîtrise agrégée d'un élève pour un topic donné."""

    model_config = ConfigDict(strict=True)

    topic: str
    p_known: float = Field(..., ge=0.0, le=1.0)
    is_at_risk: bool


class StudentSummary(BaseModel):
    """Ligne du dashboard de classe — vue agrégée, pas de PII (alias uniquement)."""

    model_config = ConfigDict(strict=True)

    student_id: UUID
    display_alias: str
    overall_mastery: float = Field(..., ge=0.0, le=1.0)
    is_at_risk: bool
    weakest_topic: str | None = None
    strongest_topic: str | None = None
    class_name: str | None = Field(
        None, description="Renseigné uniquement dans la vue enseignant multi-classes."
    )


class ClassDashboard(BaseModel):
    """Vue d'ensemble de classe — GET /teacher/dashboard/{class_id}."""

    model_config = ConfigDict(strict=True)

    class_id: UUID
    student_count: int = Field(..., ge=0)
    class_average_mastery: float = Field(..., ge=0.0, le=1.0)
    at_risk_count: int = Field(..., ge=0)
    students: list[StudentSummary]
    mastery_heatmap: dict[str, float] = Field(
        default_factory=dict, description="topic -> maîtrise moyenne de la classe"
    )


class StudentDetail(BaseModel):
    """Détail par élève — GET /teacher/student/{student_id}."""

    model_config = ConfigDict(strict=True)

    student_id: UUID
    display_alias: str
    grade_level: int
    topic_masteries: list[TopicMasterySummary]
    strengths: list[str]
    weaknesses: list[str]
    xai_trace_summary: list[dict[str, str]] = Field(
        default_factory=list, description="Traçabilité XAI condensée (agent, decision, reason)"
    )


class ClassSummary(BaseModel):
    """Métadonnées d'une classe pour la liste "Mes classes" de l'enseignant."""

    model_config = ConfigDict(strict=True)

    class_id: UUID
    name: str
    grade_level: int
    join_code: str
    student_count: int = Field(..., ge=0)
    average_mastery: float = Field(..., ge=0.0, le=1.0)
    at_risk_count: int = Field(..., ge=0)


class TeacherOverview(BaseModel):
    """Vue d'ensemble enseignant — toutes ses classes + tous ses élèves."""

    model_config = ConfigDict(strict=True)

    teacher_id: UUID
    classes: list[ClassSummary]
    all_students: list[StudentSummary]


class RecommendationItem(BaseModel):
    """Une recommandation individualisée ou d'intervention de groupe."""

    model_config = ConfigDict(strict=True)

    scope: Literal["individual", "group"]
    student_ids: list[UUID]
    topic: str
    rationale: str = Field(..., max_length=500)
    suggested_action: str = Field(..., max_length=300)
    priority: Literal["low", "medium", "high"]


class ClassRecommendations(BaseModel):
    """Réponse — GET /teacher/recommendations/{class_id}."""

    model_config = ConfigDict(strict=True)

    class_id: UUID
    individual_recommendations: list[RecommendationItem]
    group_interventions: list[RecommendationItem]
