"""Définition du graphe LangGraph — orchestration de la boucle pédagogique.

Topologie conceptuelle (section 5.1) :
    [Entry] -> planner -> generator -> tutor_present -> tutor_interact
             -> assess -> explain -> update -> [Loop vers planner | Exit]

DÉCISION DE CONCEPTION (documentée explicitement car elle diverge d'une
lecture naïve du diagramme) : dans une API HTTP réelle, "présenter un
exercice" et "évaluer la réponse à cet exercice" sont deux requêtes
séparées dans le temps (l'élève doit d'abord voir l'énoncé, réfléchir,
puis soumettre une réponse). Une seule invocation `ainvoke` du graphe ne
peut donc pas exécuter tout le cycle `planner -> generator -> ... ->
assess` de façon synchrone sans halluciner une réponse qui n'existe pas
encore. Ce module expose donc un **point d'entrée conditionnel** :

  - Si aucune `student_response` n'est fournie : le graphe exécute
    `planner -> generator -> tutor_present` et s'arrête (nouvel exercice
    présenté, en attente de la réponse de l'élève).
  - Si une `student_response` est fournie : le graphe saute directement à
    `assess -> explain` (évalue la réponse à l'exercice déjà présenté,
    met à jour BKT, explique) puis s'arrête. La replanification
    (`planner`) et la génération du PROCHAIN exercice sont déclenchées
    par le prochain appel explicite côté router
    (`action="request_exercise"`), ce qui réalise le "Loop vers planner"
    du diagramme à travers deux invocations successives plutôt qu'au sein
    d'une seule — la boucle pédagogique reste intacte au niveau du
    parcours élève, seule son incarnation technique est répartie sur deux
    appels HTTP.

Chaque nœud est une fine enveloppe async autour des fonctions pures/agents
définis dans `core/`, `student/`, `enseignant/` — ce module ne contient
aucune logique métier, uniquement le câblage du graphe (section 11.1).
"""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from core.state import LearnerState, StudentResponse
from core.xai import explain_last_decision
from enseignant.agent2 import plan_next_objective
from infrastructure.llm_client import LLMClient
from student.assessment_agent import assess_response
from student.exercices_generator import generate_exercise
from student.tutor_agent import tutor_present_node


class GraphContext(TypedDict, total=False):
    """Enveloppe du state pour LangGraph + inputs d'interaction ponctuels.

    LangGraph exige un dict-like state ; `learner_state` porte le
    `LearnerState` Pydantic immuable, les autres clés portent les inputs
    de la requête HTTP courante (non persistés dans `LearnerState`).
    """

    learner_state: LearnerState
    student_response: StudentResponse | None
    llm_client: LLMClient


async def _planner_node(ctx: GraphContext) -> GraphContext:
    new_state = plan_next_objective(ctx["learner_state"])
    return {**ctx, "learner_state": new_state}


async def _generator_node(ctx: GraphContext) -> GraphContext:
    new_state = await generate_exercise(ctx["learner_state"], llm_client=ctx.get("llm_client"))
    return {**ctx, "learner_state": new_state}


async def _tutor_present_node(ctx: GraphContext) -> GraphContext:
    new_state = tutor_present_node(ctx["learner_state"])
    return {**ctx, "learner_state": new_state}


async def _assess_node(ctx: GraphContext) -> GraphContext:
    response = ctx["student_response"]
    assert response is not None, "assess_node atteint sans student_response (bug de routage)"
    new_state = assess_response(ctx["learner_state"], response=response)
    return {**ctx, "learner_state": new_state}


async def _explain_node(ctx: GraphContext) -> GraphContext:
    explanation = explain_last_decision(ctx["learner_state"])
    new_state = ctx["learner_state"].model_copy(update={"last_explanation": explanation})
    return {**ctx, "learner_state": new_state}


def _entry_router(ctx: GraphContext) -> str:
    """Choisit le point d'entrée : présentation (pas de réponse) vs
    évaluation (réponse fournie) — voir la note de conception en tête de
    module."""
    return "assess" if ctx.get("student_response") is not None else "planner"


def build_graph() -> Any:
    """Construit et compile le `StateGraph` LangGraph EduAgent.

    Returns:
        Le graphe compilé, invocable via `graph.ainvoke(context)`.
    """
    graph = StateGraph(GraphContext)

    graph.add_node("planner", _planner_node)
    graph.add_node("generator", _generator_node)
    graph.add_node("tutor_present", _tutor_present_node)
    graph.add_node("assess", _assess_node)
    graph.add_node("explain", _explain_node)

    graph.set_conditional_entry_point(
        _entry_router, {"planner": "planner", "assess": "assess"}
    )

    # Branche présentation : planner -> generator -> tutor_present -> fin
    # de cette invocation (l'élève doit maintenant répondre).
    graph.add_edge("planner", "generator")
    graph.add_edge("generator", "tutor_present")
    graph.add_edge("tutor_present", END)
    # `tutor_interact` (indices) est géré hors-graphe côté router HTTP car
    # il est piloté par des messages utilisateur asynchrones multiples et
    # ne doit pas régénérer un exercice à chaque échange (voir
    # student/tutor_agent.py:tutor_interact_node, appelé directement par
    # l'API pour les tours "ask_hint").

    # Branche évaluation : assess -> explain -> fin de cette invocation
    # (le prochain "request_exercise" ré-entrera par "planner").
    graph.add_edge("assess", "explain")
    graph.add_edge("explain", END)

    return graph.compile()


COMPILED_GRAPH = build_graph()


async def run_presentation_cycle(
    state: LearnerState, *, llm_client: LLMClient | None = None
) -> LearnerState:
    """Exécute `planner -> generator -> tutor_present` : génère et présente
    un nouvel exercice adapté à la ZPD courante de l'élève.

    Args:
        state: État courant de l'élève.
        llm_client: Client LLM injecté (mockable en tests).

    Returns:
        Nouvel état avec `last_exercise` peuplé et les `EventTrace`
        correspondants ajoutés (Recommender -> Generator -> Tutor).
    """
    context: GraphContext = {
        "learner_state": state,
        "student_response": None,
        "llm_client": llm_client or LLMClient(),
    }
    result: GraphContext = await COMPILED_GRAPH.ainvoke(context)
    return result["learner_state"]


async def run_assessment_cycle(
    state: LearnerState,
    *,
    student_response: StudentResponse,
    llm_client: LLMClient | None = None,
) -> LearnerState:
    """Exécute `assess -> explain` : évalue la réponse à l'exercice courant.

    Args:
        state: État courant (doit contenir `last_exercise` présenté au
            préalable via `run_presentation_cycle`).
        student_response: La réponse soumise par l'élève.
        llm_client: Client LLM injecté (mockable en tests).

    Returns:
        Nouvel état avec `last_assessment`, `mastery_vector` mis à jour,
        `last_explanation` peuplé, et les `EventTrace` correspondants
        ajoutés (Assessment -> XAI).
    """
    context: GraphContext = {
        "learner_state": state,
        "student_response": student_response,
        "llm_client": llm_client or LLMClient(),
    }
    result: GraphContext = await COMPILED_GRAPH.ainvoke(context)
    return result["learner_state"]


async def run_full_cycle(
    initial_state: LearnerState,
    *,
    student_response: StudentResponse | None = None,
    llm_client: LLMClient | None = None,
) -> LearnerState:
    """Point d'entrée générique : route vers présentation ou évaluation.

    Conservé pour compatibilité et pour les cas d'usage (tests, scripts)
    où l'appelant ne veut pas distinguer explicitement les deux phases.
    Le routage réel est identique à celui utilisé en interne par le
    graphe (voir `_entry_router`).
    """
    if student_response is None:
        return await run_presentation_cycle(initial_state, llm_client=llm_client)
    return await run_assessment_cycle(
        initial_state, student_response=student_response, llm_client=llm_client
    )
