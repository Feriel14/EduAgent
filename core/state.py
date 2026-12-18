"""Contrat d'état partagé LangGraph — unique source de vérité.

Ce module définit `LearnerState`, l'état versionné et immuable (au sens
"non muté en place" — les agents produisent des deltas via `.model_copy`)
qui transite entre tous les nœuds du graphe pédagogique. Aucun agent ne
doit importer directement un module de `enseignant/` ou `student/` depuis
un autre domaine : toute communication passe par ce contrat (section 4,
"Domain Separation").
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Phrases dont la présence dans un reason_trace indique une rationalisation
# post-hoc spéculative plutôt qu'une justification factuelle ancrée dans
# l'état (cf. section 8, "XAI Uncompromising Principle").
_BANNED_SPECULATIVE_PHRASES: tuple[str, ...] = (
    "je pense que",
    "probablement",
    "peut-être",
    "il semble que",
    "je suppose",
    "il est possible que",
)


class EventTrace(BaseModel):
    """Trace d'événement structurée pour l'audit XAI.

    Chaque agent DOIT écrire une `EventTrace` dans `session_history` avant
    de rendre la main au graphe (section 8.3). L'absence de trace pour un
    nœud rend toute explication de ce nœud impossible par construction.
    """

    model_config = ConfigDict(strict=True, extra="forbid")

    agent_name: Literal[
        "Profiling", "Planner", "Generator",
        "Tutor", "Assessment", "XAI", "Dashboard", "Recommender",
    ]
    decision: str = Field(..., max_length=300, description="Action décisionnelle prise")
    reason_trace: str = Field(
        ...,
        max_length=1000,
        description="Justification factuelle basée sur les transitions d'état. PAS d'invention LLM.",
    )
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    state_hash: str = Field(..., description="SHA-256 de l'état d'entrée sérialisé")

    @field_validator("reason_trace")
    @classmethod
    def _no_posthoc(cls, v: str) -> str:
        """Rejette toute justification contenant un langage spéculatif."""
        lower = v.lower()
        for phrase in _BANNED_SPECULATIVE_PHRASES:
            if phrase in lower:
                raise ValueError(
                    f"XAI Fidelity Violation: reason_trace contient un langage "
                    f"spéculatif interdit ('{phrase}')."
                )
        return v


class MasterySnapshot(BaseModel):
    """Snapshot de maîtrise BKT pour un topic donné."""

    model_config = ConfigDict(strict=True)

    topic: str
    p_known: float = Field(..., ge=0.0, le=1.0)
    p_transit: float = Field(default=0.1, ge=0.0, le=1.0)
    p_slip: float = Field(default=0.1, ge=0.0, le=1.0)
    p_guess: float = Field(default=0.2, ge=0.0, le=1.0)
    last_updated: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ErrorAnalysis(BaseModel):
    """Résultat de l'analyse d'erreur par l'Assessment Agent."""

    model_config = ConfigDict(strict=True)

    is_correct: bool
    error_type: Optional[Literal["conceptual", "computational", "careless", "none"]] = None
    error_details: Optional[str] = Field(None, max_length=500)
    detected_misconception: Optional[str] = None


class Exercise(BaseModel):
    """Exercice généré et (idéalement) validé symboliquement."""

    model_config = ConfigDict(strict=True)

    exercise_id: UUID = Field(default_factory=uuid4)
    topic: str
    difficulty: float = Field(..., ge=0.0, le=1.0)
    problem_statement: str = Field(..., max_length=2000)
    solution_steps: list[str] = Field(default_factory=list)
    final_answer: str
    hint_levels: list[str] = Field(default_factory=list, max_length=3)
    is_validated: bool = False
    validation_method: Optional[Literal["symbolic", "template", "manual"]] = None
    generated_by: Literal["llm", "template_bank"] = "llm"


class StudentResponse(BaseModel):
    """Réponse soumise par l'élève pour l'exercice courant."""

    model_config = ConfigDict(strict=True)

    response_id: UUID = Field(default_factory=uuid4)
    exercise_id: UUID
    raw_answer: str
    reasoning_steps: Optional[list[str]] = None
    time_spent_seconds: int = Field(..., ge=0)
    hint_level_used: int = Field(default=0, ge=0, le=3)
    submitted_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class LearnerState(BaseModel):
    """État partagé central — unique source de vérité du graphe LangGraph.

    Les nœuds du graphe ne mutent JAMAIS cet objet en place : ils
    produisent une nouvelle instance via `model_copy(update={...})`, ce
    qui garantit l'auditabilité (chaque version est un point dans le
    temps reconstructible) et évite les effets de bord entre agents
    concurrents.
    """

    model_config = ConfigDict(strict=True, extra="forbid")

    student_id: UUID
    grade_level: Literal[1, 2, 3, 4, 5, 6]
    current_topic: str
    mastery_vector: dict[str, MasterySnapshot] = Field(default_factory=dict)
    zpd_bounds: tuple[float, float] = Field(default=(0.0, 1.0))

    last_exercise: Optional[Exercise] = None
    last_response: Optional[StudentResponse] = None
    last_assessment: Optional[ErrorAnalysis] = None
    last_explanation: Optional[dict[str, str]] = None

    session_history: list[EventTrace] = Field(default_factory=list)
    version: int = Field(default=0, description="Optimistic locking version")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def get_mastery(self, topic: str) -> float:
        """Retourne P(known) pour un topic, défaut = p_init BKT."""
        from core.config import SETTINGS

        snapshot = self.mastery_vector.get(topic)
        if snapshot is not None:
            return snapshot.p_known
        return SETTINGS.BKT.P_INIT

    def compute_zpd(self) -> tuple[float, float]:
        """Calcule la Zone Proximale de Développement pour le topic courant."""
        from core.config import SETTINGS

        m = self.get_mastery(self.current_topic)
        lower = max(0.0, m - SETTINGS.ZPD_LOWER_MARGIN)
        upper = min(1.0, m + SETTINGS.ZPD_UPPER_MARGIN)
        return (lower, upper)

    def with_event(self, event: EventTrace) -> "LearnerState":
        """Retourne une nouvelle version de l'état avec l'événement ajouté.

        C'est le SEUL mécanisme autorisé pour qu'un agent enregistre une
        décision : il garantit qu'aucun événement n'est perdu et que
        `version`/`updated_at` progressent de façon cohérente.
        """
        return self.model_copy(
            update={
                "session_history": [*self.session_history, event],
                "version": self.version + 1,
                "updated_at": datetime.now(UTC),
            }
        )
