"""Traçabilité XAI : hashing d'état et construction d'`EventTrace`.

Chaque décision agent doit être ancrée dans un hash reproductible de
l'état d'entrée, afin que toute explication ultérieure puisse être
vérifiée contre l'état exact qui l'a produite (section 4, Auditability).
"""

from __future__ import annotations

import hashlib
from typing import Literal

from core.state import EventTrace, LearnerState

AgentName = Literal[
    "Profiling", "Planner", "Generator",
    "Tutor", "Assessment", "XAI", "Dashboard", "Recommender",
]


def compute_state_hash(state: LearnerState) -> str:
    """Calcule le SHA-256 de la sérialisation JSON canonique de l'état.

    Utilise `model_dump_json` avec les clés triées implicitement par
    Pydantic (ordre de déclaration des champs) pour garantir la
    reproductibilité du hash pour un même contenu logique.
    """
    payload = state.model_dump_json(exclude={"session_history"}).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_trace(
    state: LearnerState,
    *,
    agent_name: AgentName,
    decision: str,
    reason_trace: str,
) -> EventTrace:
    """Construit un `EventTrace` ancré dans le hash de l'état d'entrée.

    Args:
        state: L'état AVANT la décision de l'agent (le hash porte sur cet
            état, pas sur l'état résultant).
        agent_name: Le nom de l'agent émetteur.
        decision: Résumé court (<=300 chars) de l'action prise.
        reason_trace: Justification factuelle (<=1000 chars), validée par
            `EventTrace` contre le langage spéculatif.

    Returns:
        Un `EventTrace` prêt à être ajouté via `state.with_event(...)`.
    """
    return EventTrace(
        agent_name=agent_name,
        decision=decision,
        reason_trace=reason_trace,
        state_hash=compute_state_hash(state),
    )


def append_trace(
    state: LearnerState,
    *,
    agent_name: AgentName,
    decision: str,
    reason_trace: str,
) -> LearnerState:
    """Construit un trace et retourne la nouvelle version de l'état.

    Sucre syntaxique combinant `build_trace` + `LearnerState.with_event`,
    l'appel canonique attendu en fin de chaque nœud LangGraph
    (section 8.3 : "Pas d'event log = pas d'explication possible").
    """
    trace = build_trace(
        state, agent_name=agent_name, decision=decision, reason_trace=reason_trace
    )
    return state.with_event(trace)


def last_n_events(state: LearnerState, n: int = 5) -> list[EventTrace]:
    """Retourne les `n` derniers événements de la session (pour XAI)."""
    return state.session_history[-n:]
