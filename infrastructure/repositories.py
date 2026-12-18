"""Adapter SQLAlchemy pour le port `StudentMasteryRepository` (Agent1) et
pour la persistance des mises à jour BKT depuis le domaine élève.

Traduit les modèles ORM (`infrastructure.models`) en `LearnerState`
(domaine pur). C'est le SEUL endroit où SQLAlchemy et le domaine
pédagogique se rencontrent (architecture hexagonale, section 7.2).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.curriculum import determine_current_topic
from core.state import EventTrace, LearnerState, MasterySnapshot
from infrastructure.models import EventLogEntry, LearningSession, Mastery, Student


class SqlAlchemyStudentMasteryRepository:
    """Implémentation concrète du port `enseignant.agent1.StudentMasteryRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_class_states(self, class_id: UUID) -> list[LearnerState]:
        """Reconstruit un `LearnerState` minimal par élève de la classe.

        Note: `session_history` n'est volontairement PAS chargé ici (coût
        élevé, non nécessaire pour le dashboard agrégé) ; il est chargé à
        la demande via `get_student_state` pour le détail individuel.
        """
        result = await self._session.execute(
            select(Student).where(Student.class_id == class_id)
        )
        students = result.scalars().all()

        states: list[LearnerState] = []
        for student in students:
            mastery_result = await self._session.execute(
                select(Mastery).where(Mastery.student_id == student.student_id)
            )
            masteries = mastery_result.scalars().all()
            mastery_vector = {
                m.topic: MasterySnapshot(
                    topic=m.topic,
                    p_known=m.p_known,
                    p_transit=m.p_transit,
                    p_slip=m.p_slip,
                    p_guess=m.p_guess,
                )
                for m in masteries
            }
            states.append(
                LearnerState(
                    student_id=student.student_id,
                    grade_level=student.grade_level,  # type: ignore[arg-type]
                    current_topic=determine_current_topic(
                        grade_level=student.grade_level,
                        mastery_by_topic={t: s.p_known for t, s in mastery_vector.items()},
                    ),
                    mastery_vector=mastery_vector,
                )
            )
        return states

    async def get_student_state(self, student_id: UUID) -> LearnerState | None:
        student = await self._session.get(Student, student_id)
        if student is None:
            return None

        mastery_result = await self._session.execute(
            select(Mastery).where(Mastery.student_id == student_id)
        )
        masteries = mastery_result.scalars().all()
        mastery_vector = {
            m.topic: MasterySnapshot(
                topic=m.topic,
                p_known=m.p_known,
                p_transit=m.p_transit,
                p_slip=m.p_slip,
                p_guess=m.p_guess,
            )
            for m in masteries
        }

        session_history = await _load_recent_events(self._session, student_id=student_id)

        return LearnerState(
            student_id=student.student_id,
            grade_level=student.grade_level,  # type: ignore[arg-type]
            current_topic=determine_current_topic(
                grade_level=student.grade_level,
                mastery_by_topic={t: s.p_known for t, s in mastery_vector.items()},
            ),
            mastery_vector=mastery_vector,
            session_history=session_history,
        )

    async def get_display_alias(self, student_id: UUID) -> str:
        student = await self._session.get(Student, student_id)
        return student.display_alias if student is not None else "eleve_inconnu"


async def upsert_student_mastery(
    session: AsyncSession, *, student_id: UUID, snapshot: MasterySnapshot
) -> None:
    """Persiste (crée ou met à jour) le snapshot BKT d'un élève pour un topic.

    Appelé après chaque cycle d'évaluation côté `student/router.py` — SANS
    cette persistance, les mises à jour BKT resteraient cantonnées au
    cache en mémoire de la session de tutorat et le tableau de bord
    enseignant (qui lit exclusivement la table `masteries`) ne verrait
    jamais la progression réelle des élèves.
    """
    result = await session.execute(
        select(Mastery).where(Mastery.student_id == student_id, Mastery.topic == snapshot.topic)
    )
    existing = result.scalar_one_or_none()

    if existing is not None:
        existing.p_known = snapshot.p_known
        existing.p_transit = snapshot.p_transit
        existing.p_slip = snapshot.p_slip
        existing.p_guess = snapshot.p_guess
    else:
        session.add(
            Mastery(
                student_id=student_id,
                topic=snapshot.topic,
                p_known=snapshot.p_known,
                p_transit=snapshot.p_transit,
                p_slip=snapshot.p_slip,
                p_guess=snapshot.p_guess,
            )
        )


async def _load_recent_events(
    session: AsyncSession, *, student_id: UUID, limit: int = 20
) -> list[EventTrace]:
    """Charge les `limit` derniers événements persistés d'un élève (toutes
    sessions de tutorat confondues) et les reconstruit en `EventTrace`.

    Utilisé par `get_student_state` pour que le tableau de bord enseignant
    (traçabilité XAI) reflète l'historique réel, pas seulement ce qui vit
    dans le cache mémoire de la session de tutorat en cours (qui peut
    avoir expiré ou tourner sur un autre worker).
    """
    result = await session.execute(
        select(EventLogEntry)
        .where(EventLogEntry.student_id == student_id)
        .order_by(EventLogEntry.timestamp.desc())
        .limit(limit)
    )
    rows = list(result.scalars().all())
    rows.reverse()  # ordre chronologique croissant, cohérent avec session_history

    events: list[EventTrace] = []
    for row in rows:
        events.append(
            EventTrace(
                agent_name=row.agent_name,  # type: ignore[arg-type]
                decision=row.decision,
                reason_trace=row.reason_trace,
                timestamp=row.timestamp,
                state_hash=row.state_hash,
            )
        )
    return events


async def ensure_learning_session(
    session: AsyncSession, *, session_id: UUID, student_id: UUID, topic: str
) -> None:
    """Crée la `LearningSession` conteneur si elle n'existe pas déjà
    (idempotent — appelé à chaque tour de tutorat)."""
    existing = await session.get(LearningSession, session_id)
    if existing is None:
        session.add(LearningSession(session_id=session_id, student_id=student_id, topic=topic))
        await session.flush()


async def persist_new_events(
    session: AsyncSession, *, session_id: UUID, student_id: UUID, events: list[EventTrace]
) -> None:
    """Persiste une liste (déjà filtrée par l'appelant) de nouveaux
    `EventTrace` produits pendant ce tour de tutorat.

    L'appelant (`student/router.py`) est responsable de ne passer que les
    événements pas encore persistés (delta depuis le dernier appel) —
    ce module ne fait aucune déduplication, pour rester une simple
    opération d'écriture sans état.
    """
    for event in events:
        session.add(
            EventLogEntry(
                session_id=session_id,
                student_id=student_id,
                agent_name=event.agent_name,
                decision=event.decision,
                reason_trace=event.reason_trace,
                state_hash=event.state_hash,
                timestamp=event.timestamp,
            )
        )
