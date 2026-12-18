"""Recommendation & Pedagogical Planner Agent (Agent2).

CONTRAINTE CRITIQUE (section 5.2) : source = données Agent1 uniquement ;
jamais d'hallucination pédagogique. Ce module ne produit de recommandation
que si elle est directement dérivable des `StudentSummary`/`ClassDashboard`
fournis par `enseignant.agent1` — aucun LLM n'est utilisé pour cette
logique de planification, elle reste déterministe et auditable.

Nœud LangGraph (domaine élève) : `plan_next_objective(state) -> LearnerState`
Endpoint : GET /teacher/recommendations/{class_id}
"""

from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from core.config import SETTINGS
from core.event_log import append_trace
from core.state import LearnerState
from enseignant.schemas import ClassDashboard, ClassRecommendations, RecommendationItem

_GROUP_INTERVENTION_MIN_SIZE = 3


def build_class_recommendations(
    class_id: UUID,
    *,
    dashboard: ClassDashboard,
    detailed_weaknesses: dict[UUID, list[str]],
) -> ClassRecommendations:
    """Construit les recommandations individuelles et interventions de groupe.

    Args:
        class_id: Identifiant de la classe.
        dashboard: Sortie de `enseignant.agent1.build_class_dashboard` — la
            SEULE source de vérité autorisée pour cette fonction.
        detailed_weaknesses: Mapping `student_id -> [topics faibles]`,
            typiquement obtenu en agrégeant plusieurs `StudentDetail.weaknesses`
            (Agent1). Permet de proposer des interventions de groupe précises.

    Returns:
        `ClassRecommendations` avec recommandations individuelles (tout
        élève à risque) et interventions de groupe (3+ élèves partageant
        le même point faible).
    """
    individual: list[RecommendationItem] = []
    for summary in dashboard.students:
        if not summary.is_at_risk or summary.weakest_topic is None:
            continue
        individual.append(
            RecommendationItem(
                scope="individual",
                student_ids=[summary.student_id],
                topic=summary.weakest_topic,
                rationale=(
                    f"Maîtrise globale de {summary.overall_mastery:.2f} "
                    f"(< seuil {SETTINGS.AT_RISK_MASTERY_THRESHOLD}), "
                    f"topic le plus faible identifié par Agent1 : '{summary.weakest_topic}'."
                ),
                suggested_action=(
                    f"Planifier une session ciblée sur '{summary.weakest_topic}' "
                    f"avec exercices en ZPD basse."
                ),
                priority="high" if summary.overall_mastery < 0.25 else "medium",
            )
        )

    topic_to_students: dict[str, list[UUID]] = defaultdict(list)
    for student_id, weak_topics in detailed_weaknesses.items():
        for topic in weak_topics:
            topic_to_students[topic].append(student_id)

    group_interventions: list[RecommendationItem] = []
    for topic, student_ids in topic_to_students.items():
        if len(student_ids) < _GROUP_INTERVENTION_MIN_SIZE:
            continue
        group_interventions.append(
            RecommendationItem(
                scope="group",
                student_ids=student_ids,
                topic=topic,
                rationale=(
                    f"{len(student_ids)} élèves partagent une maîtrise insuffisante "
                    f"sur '{topic}' (donnée Agent1, seuil <{SETTINGS.AT_RISK_MASTERY_THRESHOLD})."
                ),
                suggested_action=f"Organiser un atelier collectif sur '{topic}'.",
                priority="high" if len(student_ids) >= 5 else "medium",
            )
        )

    return ClassRecommendations(
        class_id=class_id,
        individual_recommendations=individual,
        group_interventions=group_interventions,
    )


def plan_next_objective(state: LearnerState) -> LearnerState:
    """Nœud LangGraph : planifie le prochain objectif d'apprentissage.

    Détermine si l'élève doit progresser vers un nouveau topic (maîtrise
    courante >= 0.95, cf. `core.bkt.is_mastered`) — auquel cas
    `current_topic` avance au topic suivant de
    `core.curriculum.PROGRESSION_SEQUENCE` — ou continuer sur le topic
    actuel avec une difficulté recalculée selon la ZPD.

    Un élève qui maîtrise tous les topics de son `grade_level` initial
    continue naturellement à progresser dans la séquence (pas de
    plafonnement artificiel à son niveau d'inscription) : c'est le
    comportement adaptatif attendu d'un tuteur qui suit le rythme réel de
    l'élève plutôt qu'un simple découpage administratif par classe.

    Args:
        state: État courant, dont `current_topic` et `mastery_vector`
            pilotent la décision.

    Returns:
        Nouvel état, avec `current_topic` mis à jour si maîtrisé, ZPD
        recalculée pour le topic (nouveau ou inchangé), et un
        `EventTrace` (agent "Recommender").
    """
    from core.bkt import is_mastered
    from core.curriculum import next_topic_after_mastery

    mastery = state.get_mastery(state.current_topic)
    mastered = is_mastered(mastery)

    if mastered:
        next_topic = next_topic_after_mastery(state.current_topic)
        topic_changed = next_topic != state.current_topic
    else:
        next_topic = state.current_topic
        topic_changed = False

    state_with_topic = (
        state.model_copy(update={"current_topic": next_topic}) if topic_changed else state
    )
    lower, upper = state_with_topic.compute_zpd()

    if topic_changed:
        decision = f"Topic '{state.current_topic}' maîtrisé (p_known={mastery:.2f}) -> progression vers '{next_topic}'."
    else:
        decision = (
            f"Topic '{state.current_topic}' {'maîtrisé (dernier de la séquence)' if mastered else 'à poursuivre'} "
            f"(p_known={mastery:.2f})."
        )
    reason = (
        f"ZPD recalculée = [{lower:.2f}, {upper:.2f}] pour topic='{next_topic}' à partir de "
        f"p_known={mastery:.2f} avec marges [-{SETTINGS.ZPD_LOWER_MARGIN}, +{SETTINGS.ZPD_UPPER_MARGIN}]."
    )
    new_state = state_with_topic.model_copy(update={"zpd_bounds": (lower, upper)})
    return append_trace(
        new_state, agent_name="Recommender", decision=decision[:300], reason_trace=reason[:1000]
    )
