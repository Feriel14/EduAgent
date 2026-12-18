"""Explainability Agent (XAI) — génération bi-niveau à partir de l'event log.

PRINCIPE UNIQUE (section 8) : "The explanation is only as faithful as the
trace it consumes." Ce module ne fait JAMAIS de post-hoc rationalization :
le LLM (s'il est utilisé) reçoit un template contraint en mode
"rephrase only" et n'a pas le droit d'inventer une justification absente
de `session_history`.

Anti-patterns interdits (section 8.1) :
  - Post-hoc rationalization ("pourquoi as-tu choisi cet exercice ?"
    répondu par une raison plausible inventée).
  - Black-box explanation (LIME/SHAP sur le LLM).

Ce module fournit une implémentation déterministe par défaut (pas de LLM
requis pour un MVP testable), et un point d'extension `explain_with_llm`
pour la variante "rephrase only" utilisant `infrastructure.llm_client`.
"""

from __future__ import annotations

from core.event_log import last_n_events
from core.exceptions import XAIFidelityError
from core.state import EventTrace, LearnerState

_FALLBACK_REASON = "Decision based on historical pattern."


def _describe_agent_action_fr_enfant(event: EventTrace) -> str:
    """Traduit un événement en une phrase encourageante pour un enfant."""
    templates: dict[str, str] = {
        "Generator": "On t'a préparé un nouvel exercice, prêt(e) à essayer ?",
        "Tutor": "Continue comme ça, je suis là pour t'aider si besoin !",
        "Assessment": "Bien joué pour avoir essayé, chaque essai t'aide à progresser !",
        "Planner": "On passe à une nouvelle étape adaptée à ton niveau !",
        "XAI": "Voici pourquoi on a fait ce choix pour toi.",
    }
    return templates.get(event.agent_name, "On avance ensemble dans ton apprentissage !")


def _describe_agent_action_fr_enseignant(event: EventTrace, state: LearnerState) -> str:
    """Construit une explication pédagogique (2-3 phrases) pour l'enseignant."""
    mastery = state.get_mastery(state.current_topic)
    lower, upper = state.zpd_bounds
    return (
        f"Agent {event.agent_name} a décidé : \"{event.decision}\". "
        f"Justification tracée : {event.reason_trace}. "
        f"Maîtrise actuelle du topic '{state.current_topic}' : {mastery:.2f} "
        f"(ZPD = [{lower:.2f}, {upper:.2f}])."
    )


def explain_last_decision(state: LearnerState) -> dict[str, str]:
    """Génère une explication bi-niveau (enfant/enseignant) déterministe.

    Source unique : `state.session_history`. Si l'historique est vide,
    lève `XAIFidelityError` plutôt que d'inventer une explication —
    "Pas d'event log = pas d'explication possible" (section 8.3).

    Args:
        state: L'état courant, dont les 5 derniers événements sont
            utilisés comme contexte (`last_n_events`).

    Returns:
        Un dict `{"child": "...", "teacher": "..."}`.

    Raises:
        XAIFidelityError: Si `session_history` est vide.
    """
    recent = last_n_events(state, n=5)
    if not recent:
        raise XAIFidelityError(
            "Impossible de générer une explication : session_history est vide. "
            "Chaque agent doit écrire un EventTrace avant que le graphe ne "
            "puisse produire une explication (section 8.3)."
        )

    last_event = recent[-1]
    child_text = _describe_agent_action_fr_enfant(last_event)
    teacher_text = _describe_agent_action_fr_enseignant(last_event, state)

    return {"child": child_text, "teacher": teacher_text}


def build_constrained_prompt(state: LearnerState, *, n: int = 5) -> str:
    """Construit le prompt contraint "rephrase only" (section 8.2).

    Ce prompt est destiné à `infrastructure.llm_client` : il interdit
    explicitement au LLM d'inventer une raison et lui impose le fallback
    "Decision based on historical pattern." si la trace est ambiguë.
    """
    events = last_n_events(state, n=n)
    event_log_json = "\n".join(
        f'{{"agent": "{e.agent_name}", "decision": "{e.decision}", '
        f'"reason": "{e.reason_trace}", "timestamp": "{e.timestamp.isoformat()}"}}'
        for e in events
    )
    return (
        "Given the following factual state transitions:\n"
        f"{event_log_json}\n\n"
        "Generate two explanations:\n"
        "1. CHILD (age 6-12, 1 sentence, encouraging): rephrase the most recent decision.\n"
        "2. TEACHER (pedagogical, 2-3 sentences): cite mastery deltas, error types, "
        "and ZPD rationale.\n\n"
        f'RULE: Do NOT invent reasons. If the trace is unclear, state "{_FALLBACK_REASON}"'
    )
