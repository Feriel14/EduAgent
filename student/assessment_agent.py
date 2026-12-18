"""Assessment Agent — classification d'erreur + mise à jour BKT déterministe.

RÈGLE ABSOLUE (section 13) : "Ne jamais laisser le LLM calculer un score
BKT." La mise à jour de maîtrise appelle exclusivement `core.bkt`
(fonctions pures). Seule la classification fine du *type* d'erreur peut,
en option, être assistée par un LLM non-critique — mais la détection
"correct/incorrect" elle-même reste une comparaison symbolique/textuelle
déterministe, jamais un jugement LLM.

Nœud LangGraph : `assess_response(state) -> LearnerState`.
"""

from __future__ import annotations

import re

from core.bkt import update_snapshot
from core.config import SETTINGS
from core.event_log import append_trace
from core.exceptions import PedagogicalException
from core.state import ErrorAnalysis, LearnerState, MasterySnapshot, StudentResponse


def _normalize_answer(raw: str) -> str:
    """Normalise une réponse texte pour comparaison (espaces, virgule décimale)."""
    return re.sub(r"\s+", "", raw.strip().lower().replace(",", "."))


def compare_answers(student_answer: str, correct_answer: str) -> bool:
    """Compare la réponse élève à la solution après normalisation basique.

    Comparaison textuelle normalisée (pas de tolérance flottante pour le
    MVP arithmétique entier grades 3-4) — volontairement simple et
    déterministe (section 3 : "normalisation basique").
    """
    return _normalize_answer(student_answer) == _normalize_answer(correct_answer)


def classify_error(
    *,
    is_correct: bool,
    hint_level_used: int,
    time_spent_seconds: int,
    expected_time_seconds: int = 60,
) -> ErrorAnalysis:
    """Classifie le type d'erreur selon des heuristiques déterministes.

    Heuristiques MVP (remplaçables par un modèle plus fin post-MVP) :
      - `careless` : temps très court (< 30% du temps attendu) ET aucun
        indice utilisé -> réponse précipitée sans réflexion.
      - `conceptual` : indices utilisés jusqu'au niveau max (3) sans
        succès -> incompréhension du concept sous-jacent.
      - `computational` : cas par défaut d'erreur -> erreur de calcul
        isolée malgré une démarche correcte.
      - `none` : réponse correcte.

    Args:
        is_correct: Résultat de `compare_answers`.
        hint_level_used: Niveau d'indice utilisé par l'élève (0-3).
        time_spent_seconds: Temps passé sur l'exercice.
        expected_time_seconds: Temps de référence pour ce niveau de
            difficulté (calibré par topic dans une version future).

    Returns:
        `ErrorAnalysis` avec `error_type` défini uniquement si incorrect.
    """
    if is_correct:
        return ErrorAnalysis(is_correct=True, error_type="none", error_details=None)

    if hint_level_used >= 3:
        return ErrorAnalysis(
            is_correct=False,
            error_type="conceptual",
            error_details="Indices épuisés (niveau 3) sans réponse correcte : "
            "le concept sous-jacent n'est probablement pas acquis.",
        )

    if time_spent_seconds < 0.3 * expected_time_seconds and hint_level_used == 0:
        return ErrorAnalysis(
            is_correct=False,
            error_type="careless",
            error_details=f"Réponse soumise en {time_spent_seconds}s "
            f"(< 30% du temps attendu {expected_time_seconds}s), sans indice demandé.",
        )

    return ErrorAnalysis(
        is_correct=False,
        error_type="computational",
        error_details="Erreur de calcul isolée malgré une démarche apparemment engagée.",
    )


def assess_response(
    state: LearnerState, *, response: StudentResponse
) -> LearnerState:
    """Nœud LangGraph : évalue la réponse élève et met à jour le BKT.

    Args:
        state: État courant (doit contenir `last_exercise`).
        response: La réponse soumise par l'élève.

    Returns:
        Nouvel état avec `last_response`, `last_assessment`,
        `mastery_vector` mis à jour, et un `EventTrace` (agent
        "Assessment").

    Raises:
        PedagogicalException: Si aucun exercice actif n'existe pour
            valider la cohérence de `response.exercise_id`.
    """
    if state.last_exercise is None:
        raise PedagogicalException("assess_response appelé sans exercice actif.")
    if response.exercise_id != state.last_exercise.exercise_id:
        raise PedagogicalException(
            "response.exercise_id ne correspond pas à state.last_exercise.exercise_id "
            "— incohérence de session."
        )

    is_correct = compare_answers(response.raw_answer, state.last_exercise.final_answer)
    error_analysis = classify_error(
        is_correct=is_correct,
        hint_level_used=response.hint_level_used,
        time_spent_seconds=response.time_spent_seconds,
    )

    topic = state.current_topic
    prior_snapshot = state.mastery_vector.get(
        topic, MasterySnapshot(topic=topic, p_known=SETTINGS.BKT.P_INIT)
    )
    updated_snapshot = update_snapshot(prior_snapshot, is_correct=is_correct)
    mastery_delta = updated_snapshot.p_known - prior_snapshot.p_known

    new_mastery_vector = {**state.mastery_vector, topic: updated_snapshot}
    new_state = state.model_copy(
        update={
            "last_response": response,
            "last_assessment": error_analysis,
            "mastery_vector": new_mastery_vector,
        }
    )

    decision = (
        f"Réponse {'correcte' if is_correct else 'incorrecte'} "
        f"(erreur={error_analysis.error_type})."
    )
    reason = (
        f"BKT topic='{topic}': p_known {prior_snapshot.p_known:.3f} -> "
        f"{updated_snapshot.p_known:.3f} (delta={mastery_delta:+.3f}). "
        f"hint_level_used={response.hint_level_used}, "
        f"time_spent={response.time_spent_seconds}s."
    )
    return append_trace(
        new_state, agent_name="Assessment", decision=decision[:300], reason_trace=reason[:1000]
    )
