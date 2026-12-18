"""Recommandations IA — devoirs suggérés et répartition du temps de révision.

PRINCIPE (cohérent avec `student.exercices_generator` et `core.xai`) :
le LLM ne décide JAMAIS QUOI recommander — cette décision vient toujours
de données réelles (les points faibles calculés par BKT, exposés via
`enseignant.agent1.build_student_detail(...).weaknesses`). Le LLM sert
UNIQUEMENT à formuler une phrase encourageante autour d'une décision déjà
prise par du code déterministe. Si le LLM échoue ou n'est pas configuré,
un texte de repli déterministe est utilisé — la fonctionnalité reste
utilisable à 100% sans API LLM (même filet de sécurité que la banque de
templates d'exercices).
"""

from __future__ import annotations

from dataclasses import dataclass

from core.curriculum import topic_label
from core.exceptions import LLMException
from infrastructure.llm_client import LLMClient

_MAX_SUGGESTED_TASKS = 3
_DEFAULT_WEEKLY_BUDGET_MINUTES = 60
_BLOCK_DURATION_MINUTES = 20
_STUDY_DAYS = (0, 2, 4)  # lundi, mercredi, vendredi
_STUDY_START_MINUTE = 16 * 60  # 16h00, créneau après l'école par défaut


@dataclass(frozen=True, slots=True)
class SuggestedTask:
    title: str
    description: str
    topic: str


@dataclass(frozen=True, slots=True)
class SuggestedStudyBlock:
    day_of_week: int
    start_minute: int
    duration_minutes: int
    topic: str


def _fallback_task_description(topic: str) -> str:
    return f"Quelques exercices supplémentaires sur « {topic_label(topic)} » pour renforcer tes acquis."


async def suggest_homework_tasks(
    weak_topics: list[str], *, llm_client: LLMClient | None = None
) -> list[SuggestedTask]:
    """Génère jusqu'à 3 suggestions de devoirs à partir des points faibles
    RÉELS d'un élève (calculés par BKT, jamais devinés par le LLM).

    Args:
        weak_topics: Liste des topics à risque de l'élève, typiquement
            `StudentDetail.weaknesses` (déjà calculé par
            `enseignant.agent1.build_student_detail`).
        llm_client: Client LLM injecté (mockable en tests). Si `None`,
            un client par défaut est construit ; en cas d'échec réseau,
            bascule sur `_fallback_task_description`.

    Returns:
        Une liste de `SuggestedTask` (titre + description + topic),
        jamais plus de `_MAX_SUGGESTED_TASKS`, jamais vide si
        `weak_topics` est non vide.
    """
    selected = weak_topics[:_MAX_SUGGESTED_TASKS]
    if not selected:
        return []

    client = llm_client or LLMClient()
    labels = [topic_label(t) for t in selected]

    try:
        prompt = (
            "A student is struggling with these French primary-school math topics: "
            f"{', '.join(labels)}. For EACH topic, write ONE short, warm, encouraging "
            "sentence in French (max 20 words) suggesting a homework task to practice it. "
            'Respond ONLY with a JSON object: {"descriptions": ["<sentence for topic 1>", ...]} '
            "in the same order as the topics given."
        )
        response = await client.complete(prompt, model_tier="non_critical", max_tokens=400, force_json=True)
        parsed = LLMClient.parse_json_response(response.text)
        descriptions = parsed.get("descriptions", [])
        if len(descriptions) != len(selected):
            raise LLMException("Nombre de descriptions renvoyées par le LLM incohérent.")
    except LLMException:
        descriptions = [_fallback_task_description(t) for t in selected]

    return [
        SuggestedTask(title=f"Réviser : {topic_label(topic)}", description=description, topic=topic)
        for topic, description in zip(selected, descriptions, strict=True)
    ]


def suggest_study_plan(
    weak_topics: list[str], *, weekly_budget_minutes: int = _DEFAULT_WEEKLY_BUDGET_MINUTES
) -> list[SuggestedStudyBlock]:
    """Répartit un budget de temps hebdomadaire sur les topics les plus
    faibles — fonction PURE, déterministe, aucun appel LLM.

    Algorithme : jusqu'à 3 créneaux de `_BLOCK_DURATION_MINUTES`, un par
    topic faible, placés lundi/mercredi/vendredi à 16h00 par défaut. Si
    l'élève n'a aucun point faible identifié, retourne une liste vide
    (rien à recommander — pas de créneau inventé sans donnée réelle).

    Args:
        weak_topics: Topics à risque de l'élève, du plus faible au moins
            faible (ordre déjà porté par `StudentDetail.weaknesses`).
        weekly_budget_minutes: Budget total hebdomadaire disponible ;
            limite le nombre de créneaux proposés.

    Returns:
        Une liste de `SuggestedStudyBlock`, un par topic faible retenu.
    """
    max_blocks = min(_MAX_SUGGESTED_TASKS, weekly_budget_minutes // _BLOCK_DURATION_MINUTES)
    selected = weak_topics[:max_blocks]

    return [
        SuggestedStudyBlock(
            day_of_week=_STUDY_DAYS[i % len(_STUDY_DAYS)],
            start_minute=_STUDY_START_MINUTE,
            duration_minutes=_BLOCK_DURATION_MINUTES,
            topic=topic,
        )
        for i, topic in enumerate(selected)
    ]


async def suggest_study_plan_note(
    weak_topics: list[str], *, llm_client: LLMClient | None = None
) -> str:
    """Génère UNE phrase d'accompagnement motivante pour le planning
    suggéré. Best-effort : ne fait jamais échouer l'appelant, retombe sur
    un texte déterministe si le LLM échoue ou si `weak_topics` est vide.
    """
    if not weak_topics:
        return "Continue comme ça, aucun point faible identifié pour le moment !"

    labels = [topic_label(t) for t in weak_topics[:_MAX_SUGGESTED_TASKS]]
    fallback = (
        f"Ce planning te propose de courtes séances régulières sur {', '.join(labels)} "
        "pour progresser tranquillement, un peu chaque semaine."
    )
    try:
        client = llm_client or LLMClient()
        prompt = (
            f"A student needs to practice these math topics: {', '.join(labels)}. "
            "Write ONE short, warm, encouraging French sentence (max 30 words) introducing "
            "a weekly study plan built around short regular sessions on these topics. "
            "Respond with plain text only, no JSON, no quotes."
        )
        response = await client.complete(prompt, model_tier="non_critical", max_tokens=120)
        text = response.text.strip().strip('"')
        return text or fallback
    except LLMException:
        return fallback
