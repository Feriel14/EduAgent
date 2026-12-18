"""Schémas Pydantic v2 du domaine Élève — I/O des endpoints student/.

Ces schémas sont des DTOs d'API, distincts des modèles de domaine dans
`core.state` (qui vivent dans `LearnerState`). Cette séparation permet de
faire évoluer le contrat HTTP sans casser le contrat interne du graphe.
"""

from __future__ import annotations

from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from core.state import ErrorAnalysis, Exercise


class TutorRequest(BaseModel):
    """Requête d'interaction envoyée par le client élève.

    NOTE: pas de `student_id` ici — l'identité de l'élève est dérivée du
    cookie de session côté serveur (`api.auth.get_student_id_from_cookie`),
    jamais du corps de la requête. Un client ne peut donc pas usurper un
    autre élève en modifiant le payload JSON (section 7.3, durcissement
    par rapport à la V1 qui acceptait `student_id` en clair).

    Pas de `strict=True` non plus (contrairement aux modèles de domaine
    internes de `core.state`) : ce schéma désérialise du JSON brut envoyé
    par un client HTTP, où `session_id` arrive nécessairement comme une
    chaîne de caractères. Le mode strict interdirait la coercion standard
    `str -> UUID` de Pydantic et ferait échouer TOUTE requête légitime
    avec une erreur 422 — la validation de format reste entière (une
    chaîne non-UUID est toujours rejetée), seule la coercion de type est
    autorisée.
    """

    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    message: Optional[str] = Field(
        None, max_length=500, description="Message libre de l'élève (ex: 'je suis bloqué')"
    )
    action: Literal["request_exercise", "ask_hint", "submit_answer"] = "request_exercise"
    raw_answer: Optional[str] = Field(None, max_length=200)
    time_spent_seconds: Optional[int] = Field(None, ge=0)


class TutorResponse(BaseModel):
    """Réponse du Tutor Agent — jamais la solution avant le niveau d'indice 3."""

    model_config = ConfigDict(strict=True)

    session_id: UUID
    tone: Literal["encourageant", "neutre", "felicitations"]
    message: str = Field(..., max_length=500)
    exercise: Optional[Exercise] = None
    hint_level: int = Field(default=0, ge=0, le=3)
    hint_text: Optional[str] = None
    is_final_hint_before_answer: bool = Field(
        default=False, description="True si hint_level==3, réponse dévoilée au prochain tour"
    )


class AssessmentRequest(BaseModel):
    """Requête interne de déclenchement de l'évaluation d'une réponse.

    Pas de `strict=True` pour la même raison que `TutorRequest` : ce
    schéma est destiné à désérialiser du JSON HTTP entrant.
    """

    model_config = ConfigDict(extra="forbid")

    student_id: UUID
    exercise_id: UUID
    raw_answer: str = Field(..., max_length=200)
    time_spent_seconds: int = Field(..., ge=0)
    hint_level_used: int = Field(default=0, ge=0, le=3)


class AssessmentResponse(BaseModel):
    """Résultat exposé au client après évaluation."""

    model_config = ConfigDict(strict=True)

    exercise_id: UUID
    result: ErrorAnalysis
    new_mastery: float = Field(..., ge=0.0, le=1.0)
    mastery_delta: float
    child_message: str = Field(..., max_length=300)
