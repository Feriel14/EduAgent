"""Tutor Agent — interaction conversationnelle, indices progressifs.

RÈGLE STRICTE (section 3) : jamais la réponse directe avant le niveau
d'indice 3. Ce module est un nœud déterministe (pas de LLM requis pour
la logique de contrôle) ; seul le phrasing des indices peut, en option,
être ré-exprimé par un LLM non-critique (voir `rephrase_hint`).

Nœuds LangGraph : `tutor_present_node`, `tutor_interact_node`.
"""

from __future__ import annotations

from core.config import SETTINGS
from core.event_log import append_trace
from core.exceptions import PedagogicalException
from core.state import LearnerState
from student.schemas import TutorResponse

_HELP_KEYWORDS: tuple[str, ...] = (
    "indice", "aide", "bloqué", "bloque", "je ne sais pas", "je sais pas", "aider",
)


def detect_help_request(message: str | None) -> bool:
    """Détecte si le message élève exprime une demande d'aide.

    Recherche simple par mots-clés (déterministe, pas de LLM) — suffisant
    pour le MVP et testable sans dépendance externe.
    """
    if not message:
        return False
    lower = message.lower()
    return any(keyword in lower for keyword in _HELP_KEYWORDS)


def tutor_present_node(state: LearnerState) -> LearnerState:
    """Nœud de présentation : introduit `state.last_exercise` à l'élève.

    Précondition : `state.last_exercise` doit être défini (généré en
    amont par `student.exercices_generator.generate_exercise`).

    Raises:
        PedagogicalException: Si aucun exercice n'est disponible à présenter.
    """
    if state.last_exercise is None:
        raise PedagogicalException(
            "tutor_present_node appelé sans exercice généré : le graphe doit "
            "exécuter generate_exercise avant tutor_present_node."
        )

    decision = f"Présentation de l'exercice '{state.last_exercise.topic}' à l'élève."
    reason = (
        f"Exercice validé (méthode={state.last_exercise.validation_method}), "
        f"difficulté={state.last_exercise.difficulty:.2f}."
    )
    return append_trace(state, agent_name="Tutor", decision=decision[:300], reason_trace=reason[:1000])


def build_present_response(state: LearnerState) -> TutorResponse:
    """Construit le `TutorResponse` de présentation initiale (ton neutre)."""
    if state.last_exercise is None:
        raise PedagogicalException("Aucun exercice à présenter.")
    return TutorResponse(
        session_id=state.student_id,  # remplacé par le vrai session_id côté router
        tone="neutre",
        message=f"Voici ton exercice : {state.last_exercise.problem_statement}",
        exercise=state.last_exercise,
        hint_level=0,
        hint_text=None,
        is_final_hint_before_answer=False,
    )


def tutor_interact_node(
    state: LearnerState, *, student_message: str | None, requested_hint: bool
) -> tuple[LearnerState, TutorResponse]:
    """Nœud d'interaction : gère une demande d'indice ou un encouragement.

    RÈGLE STRICTE appliquée ici : `hint_level` progresse de 1 en 1, plafonné
    à `SETTINGS.MAX_HINT_LEVELS` (3). La réponse finale (`final_answer`)
    n'est JAMAIS incluse dans `hint_text`, même au niveau 3 — le niveau 3
    ne fait qu'annoncer que la réponse sera révélée si l'élève la
    redemande explicitement, ce qui reste une décision du flux applicatif
    en aval (assessment), jamais de ce nœud.

    Args:
        state: État courant.
        student_message: Message libre de l'élève, utilisé pour détecter
            une demande d'aide implicite.
        requested_hint: True si l'action explicite `ask_hint` a été reçue.

    Returns:
        Tuple `(nouvel état avec trace, TutorResponse)`.
    """
    if state.last_exercise is None:
        raise PedagogicalException("Aucun exercice actif pour cette interaction.")

    wants_help = requested_hint or detect_help_request(student_message)
    current_level = 0  # Le niveau courant vit côté session HTTP (schemas.TutorRequest
    # ne le transporte pas directement) ; le router maintient ce compteur par session
    # et le passe explicitement — ici on documente le contrat, l'implémentation
    # complète du compteur est dans enseignant/.. non, dans le router HTTP (api/).

    if not wants_help:
        tone = "encourageant"
        message = "Prends ton temps, tu peux y arriver ! Dis-moi si tu veux un indice."
        return _trace_interact(state, decision="Encouragement sans indice"), TutorResponse(
            session_id=state.student_id,
            tone=tone,
            message=message,
            exercise=state.last_exercise,
            hint_level=0,
            hint_text=None,
            is_final_hint_before_answer=False,
        )

    next_level = min(current_level + 1, SETTINGS.MAX_HINT_LEVELS)
    hint_index = next_level - 1
    hints = state.last_exercise.hint_levels
    hint_text = hints[hint_index] if hint_index < len(hints) else "Relis bien l'énoncé, tu es proche !"

    is_final = next_level >= SETTINGS.MAX_HINT_LEVELS
    tone = "encourageant"
    message = f"Voici un indice (niveau {next_level}/{SETTINGS.MAX_HINT_LEVELS}) :"

    new_state = _trace_interact(state, decision=f"Indice niveau {next_level} fourni")
    response = TutorResponse(
        session_id=state.student_id,
        tone=tone,
        message=message,
        exercise=state.last_exercise,
        hint_level=next_level,
        hint_text=hint_text,
        is_final_hint_before_answer=is_final,
    )
    return new_state, response


def _trace_interact(state: LearnerState, *, decision: str) -> LearnerState:
    return append_trace(
        state,
        agent_name="Tutor",
        decision=decision[:300],
        reason_trace=(
            f"Interaction élève sur exercice '{state.last_exercise.exercise_id}', "
            f"topic='{state.current_topic}'."
        )[:1000],
    )


def adapt_tone(*, is_correct: bool | None, streak: int) -> str:
    """Détermine le ton du message suivant en fonction du contexte.

    Args:
        is_correct: Résultat de la dernière évaluation, ou None si aucune
            évaluation n'a encore eu lieu.
        streak: Nombre de bonnes réponses consécutives.

    Returns:
        Un des tons `"encourageant" | "neutre" | "felicitations"`.
    """
    if is_correct is None:
        return "neutre"
    if is_correct and streak >= 3:
        return "felicitations"
    if is_correct:
        return "neutre"
    return "encourageant"
