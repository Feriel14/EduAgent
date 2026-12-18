"""Teacher Dashboard Agent (Agent1) — agrégation de classe, détail élève.

CONTRAINTE CRITIQUE (section 5.2) : pas de PII exposée, données agrégées
uniquement. Ce module ne manipule que `display_alias` (pseudonyme), jamais
de nom réel ou d'email.

Ce module est découplé de la couche de persistance via le protocole
`StudentMasteryRepository` (port), respectant l'architecture hexagonale
(section 7.2) : `infrastructure/` fournit l'adapter concret (SQLAlchemy),
`enseignant/agent1.py` ne connaît que l'interface.
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from core.bkt import is_at_risk
from core.config import SETTINGS
from core.event_log import build_trace
from core.state import LearnerState
from enseignant.schemas import (
    ClassDashboard,
    ClassSummary,
    StudentDetail,
    StudentSummary,
    TeacherOverview,
    TopicMasterySummary,
)


class StudentMasteryRepository(Protocol):
    """Port : accès en lecture aux états d'apprentissage d'une classe.

    L'implémentation concrète (adapter) vit dans `infrastructure/` et
    interroge PostgreSQL via SQLAlchemy ; ce protocole permet de tester
    `agent1.py` avec un simple stub in-memory (voir tests).
    """

    async def get_class_states(self, class_id: UUID) -> list[LearnerState]:
        """Retourne l'état d'apprentissage courant de chaque élève de la classe."""
        ...

    async def get_student_state(self, student_id: UUID) -> LearnerState | None:
        """Retourne l'état d'apprentissage courant d'un élève, ou None si inconnu."""
        ...

    async def get_display_alias(self, student_id: UUID) -> str:
        """Retourne le pseudonyme pédagogique (jamais le nom réel)."""
        ...


def _overall_mastery(state: LearnerState) -> float:
    """Moyenne simple des p_known sur tous les topics observés."""
    if not state.mastery_vector:
        return SETTINGS.BKT.P_INIT
    values = [snap.p_known for snap in state.mastery_vector.values()]
    return sum(values) / len(values)


def _summarize_student(state: LearnerState, alias: str) -> StudentSummary:
    overall = _overall_mastery(state)
    weakest = None
    strongest = None
    if state.mastery_vector:
        weakest = min(state.mastery_vector.items(), key=lambda kv: kv[1].p_known)[0]
        strongest = max(state.mastery_vector.items(), key=lambda kv: kv[1].p_known)[0]
    return StudentSummary(
        student_id=state.student_id,
        display_alias=alias,
        overall_mastery=overall,
        is_at_risk=is_at_risk(overall, threshold=SETTINGS.AT_RISK_MASTERY_THRESHOLD),
        weakest_topic=weakest,
        strongest_topic=strongest,
    )


async def build_class_dashboard(
    class_id: UUID, *, repository: StudentMasteryRepository
) -> ClassDashboard:
    """Construit `ClassDashboard` — GET /teacher/dashboard/{class_id}.

    Args:
        class_id: Identifiant de la classe.
        repository: Port d'accès aux données (injecté).

    Returns:
        Un `ClassDashboard` entièrement agrégé, sans aucune donnée
        individuelle brute au-delà de l'alias pseudonymisé.
    """
    states = await repository.get_class_states(class_id)

    summaries: list[StudentSummary] = []
    topic_totals: dict[str, list[float]] = {}

    for state in states:
        alias = await repository.get_display_alias(state.student_id)
        summary = _summarize_student(state, alias)
        summaries.append(summary)

        for topic, snapshot in state.mastery_vector.items():
            topic_totals.setdefault(topic, []).append(snapshot.p_known)

    heatmap = {topic: sum(values) / len(values) for topic, values in topic_totals.items()}
    class_average = (
        sum(s.overall_mastery for s in summaries) / len(summaries) if summaries else 0.0
    )
    at_risk_count = sum(1 for s in summaries if s.is_at_risk)

    return ClassDashboard(
        class_id=class_id,
        student_count=len(summaries),
        class_average_mastery=class_average,
        at_risk_count=at_risk_count,
        students=summaries,
        mastery_heatmap=heatmap,
    )


async def build_teacher_overview(
    teacher_id: UUID,
    *,
    classes: list[tuple[UUID, str, int, str]],
    repository: StudentMasteryRepository,
) -> TeacherOverview:
    """Construit la vue d'ensemble enseignant — toutes classes, tous élèves.

    Réutilise `build_class_dashboard` classe par classe plutôt que de
    dupliquer la logique d'agrégation : la vue multi-classes n'est qu'une
    fusion de plusieurs `ClassDashboard`, jamais une nouvelle source de
    vérité.

    Args:
        teacher_id: Identifiant de l'enseignant.
        classes: Métadonnées de classe `(class_id, name, grade_level,
            join_code)`, typiquement issues de
            `infrastructure.auth_repository.list_classes_for_teacher`
            (volontairement découplé de ce module : la gestion de compte
            enseignant/classe n'est pas une préoccupation pédagogique).
        repository: Port d'accès aux données de maîtrise (injecté).

    Returns:
        `TeacherOverview` avec le résumé de chaque classe et la liste
        fusionnée de tous les élèves (avec `class_name` renseigné).
    """
    class_summaries: list[ClassSummary] = []
    all_students: list[StudentSummary] = []

    for class_id, name, _grade_level, join_code in classes:
        dashboard = await build_class_dashboard(class_id, repository=repository)
        class_summaries.append(
            ClassSummary(
                class_id=class_id,
                name=name,
                grade_level=_grade_level,
                join_code=join_code,
                student_count=dashboard.student_count,
                average_mastery=dashboard.class_average_mastery,
                at_risk_count=dashboard.at_risk_count,
            )
        )
        for student in dashboard.students:
            all_students.append(student.model_copy(update={"class_name": name}))

    return TeacherOverview(teacher_id=teacher_id, classes=class_summaries, all_students=all_students)


async def build_student_detail(
    student_id: UUID, *, repository: StudentMasteryRepository
) -> StudentDetail | None:
    """Construit `StudentDetail` — GET /teacher/student/{student_id}.

    Inclut un résumé condensé de la traçabilité XAI (les 10 derniers
    événements) pour l'audit pédagogique par l'enseignant.

    Returns:
        `None` si l'élève est introuvable (le router mappe vers HTTP 404).
    """
    state = await repository.get_student_state(student_id)
    if state is None:
        return None

    alias = await repository.get_display_alias(student_id)
    topic_masteries = [
        TopicMasterySummary(
            topic=topic,
            p_known=snap.p_known,
            is_at_risk=is_at_risk(snap.p_known, threshold=SETTINGS.AT_RISK_MASTERY_THRESHOLD),
        )
        for topic, snap in state.mastery_vector.items()
    ]
    strengths = [t.topic for t in topic_masteries if t.p_known >= 0.7]
    weaknesses = [t.topic for t in topic_masteries if t.is_at_risk]

    xai_summary = [
        {"agent": e.agent_name, "decision": e.decision, "reason": e.reason_trace}
        for e in state.session_history[-10:]
    ]

    # Trace de la décision d'agrégation elle-même (Dashboard émet aussi un event,
    # utile pour l'audit "qui a consulté quoi").
    _ = build_trace(
        state,
        agent_name="Dashboard",
        decision="Construction du détail élève pour consultation enseignant.",
        reason_trace=f"Agrégation de {len(topic_masteries)} topics, "
        f"{len(weaknesses)} en zone à risque (<{SETTINGS.AT_RISK_MASTERY_THRESHOLD}).",
    )

    return StudentDetail(
        student_id=student_id,
        display_alias=alias,
        grade_level=state.grade_level,
        topic_masteries=topic_masteries,
        strengths=strengths,
        weaknesses=weaknesses,
        xai_trace_summary=xai_summary,
    )
