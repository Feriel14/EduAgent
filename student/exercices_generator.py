"""Exercise Generator Agent — génération hybride LLM + banque de templates.

RÈGLE ABSOLUE : Zero Math Hallucination Policy (section 4, 9). Aucun
exercice n'est présenté à l'élève sans être passé par
`core.validators.validate_arithmetic_exercise`. Après
`SETTINGS.GENERATOR_MAX_RETRIES` échecs du LLM, fallback automatique vers
`core.validators.get_fallback_exercise`.

Génération "basée sur le niveau de classe" : le prompt système est
construit dynamiquement à partir de `core.curriculum.CURRICULUM`, qui
fournit pour chaque topic un `generation_guidance` précis (plages de
valeurs, format attendu de `problem_expression`, contraintes propres au
niveau scolaire — ex. pas de retenue en grade 1-2, notation décimale au
point en grade 5-6). Le LLM ne choisit jamais lui-même le topic ni son
niveau de difficulté : ces deux paramètres viennent de l'état pédagogique
(`state.current_topic`, `state.compute_zpd()`), le LLM ne fait que
formuler un exercice CONFORME à la consigne qu'on lui donne.

Nœud LangGraph : `generate_exercise(state) -> LearnerState`.
"""

from __future__ import annotations

from core.config import SETTINGS
from core.curriculum import get_topic
from core.event_log import append_trace
from core.exceptions import LLMException, ValidationException
from core.state import Exercise, LearnerState
from core.validators import get_fallback_exercise, validate_arithmetic_exercise
from infrastructure.llm_client import LLMClient

_BASE_SYSTEM_PROMPT = """You are a math exercise generator for French primary school \
students (grades CP to CM2, i.e. grade_level 1 to 6). You will be given a specific \
topic, its curriculum guidance, the student's grade level, and a target difficulty \
in [0,1]. Respond ONLY with JSON matching this schema:
{
  "problem_expression": "<pure arithmetic expression, e.g. '347 + 128'>",
  "problem_statement": "<French sentence presenting the problem to a child>",
  "final_answer": "<the numeric answer as a string>",
  "solution_steps": ["<step 1>", "<step 2>"],
  "hint_levels": ["<hint 1, gentle nudge>", "<hint 2, more specific>", "<hint 3, almost the answer>"]
}
The problem_expression MUST be a raw evaluable arithmetic expression using ONLY \
digits, +, -, *, /, parentheses, and a decimal point if needed -- no words, no \
LaTeX, no percent sign, no unit symbols, no letters of any kind. Follow the \
topic-specific guidance EXACTLY, especially for how problem_expression must be \
constructed -- it will be checked by an exact symbolic validator, so any deviation \
from the requested format causes the exercise to be rejected."""


async def generate_exercise(
    state: LearnerState, *, llm_client: LLMClient | None = None
) -> LearnerState:
    """Nœud LangGraph : génère un exercice validé pour le topic/ZPD courants.

    Args:
        state: État courant (utilise `current_topic`, `grade_level` et
            `compute_zpd()`).
        llm_client: Client LLM injecté (facilite le mock en tests).

    Returns:
        Une nouvelle version de `state` avec `last_exercise` peuplé et un
        `EventTrace` ajouté (agent "Generator").
    """
    client = llm_client or LLMClient()
    lower, upper = state.compute_zpd()
    target_difficulty = (lower + upper) / 2.0

    exercise: Exercise | None = None
    last_failure_reason = ""

    for _attempt in range(SETTINGS.GENERATOR_MAX_RETRIES + 1):
        try:
            candidate = await _generate_llm_candidate(
                client,
                topic=state.current_topic,
                grade_level=state.grade_level,
                difficulty=target_difficulty,
            )
        except (LLMException, ValidationException) as exc:
            last_failure_reason = str(exc)
            continue

        validation = validate_arithmetic_exercise(
            candidate["problem_expression"], candidate["final_answer"]
        )
        if validation.is_valid:
            exercise = Exercise(
                topic=state.current_topic,
                difficulty=target_difficulty,
                problem_statement=candidate["problem_statement"],
                solution_steps=candidate["solution_steps"],
                final_answer=candidate["final_answer"],
                hint_levels=candidate["hint_levels"][: SETTINGS.MAX_HINT_LEVELS],
                is_validated=True,
                validation_method="symbolic",
                generated_by="llm",
            )
            break
        last_failure_reason = validation.error_message or "Validation symbolique échouée."

    if exercise is None:
        # Fallback obligatoire vers la banque de templates (section 9).
        exercise = get_fallback_exercise(state.current_topic)
        decision = f"Fallback template bank après échec de validation LLM: {last_failure_reason}"
    else:
        decision = f"Exercice LLM validé symboliquement (difficulté={target_difficulty:.2f})"

    new_state = state.model_copy(update={"last_exercise": exercise})
    return append_trace(
        new_state,
        agent_name="Generator",
        decision=decision[:300],
        reason_trace=(
            f"Topic='{state.current_topic}' (grade={state.grade_level}), "
            f"ZPD=[{lower:.2f},{upper:.2f}], is_validated={exercise.is_validated}, "
            f"method={exercise.validation_method}."
        )[:1000],
    )


async def _generate_llm_candidate(
    client: LLMClient, *, topic: str, grade_level: int, difficulty: float
) -> dict[str, object]:
    """Appelle le LLM et parse le JSON candidat (sans validation symbolique).

    Le prompt utilisateur inclut le `generation_guidance` du curriculum
    pour ce topic — c'est le mécanisme concret par lequel la génération
    est "basée sur le niveau de classe" : un même topic générique
    ("division_euclidienne") est instancié avec des plages de valeurs et
    un format d'expression différents selon ce que dicte le curriculum,
    jamais laissé à l'appréciation libre du LLM.
    """
    topic_definition = get_topic(topic)
    guidance = (
        topic_definition.generation_guidance
        if topic_definition is not None
        else "Aucune consigne spécifique disponible pour ce topic ; reste simple et sûr."
    )
    domain = topic_definition.domain if topic_definition is not None else "nombres_et_calculs"

    prompt = (
        f"Topic: {topic} (domaine: {domain})\n"
        f"Student grade level (1=CP ... 6=CM2): {grade_level}\n"
        f"Target difficulty (0=easy, 1=hard): {difficulty:.2f}\n"
        f"Curriculum guidance for this topic (FOLLOW EXACTLY): {guidance}"
    )
    response = await client.complete(
        prompt,
        model_tier="critical",
        system=_BASE_SYSTEM_PROMPT,
        force_json=True,
        max_tokens=800,
    )
    parsed = LLMClient.parse_json_response(response.text)
    required_keys = {
        "problem_expression",
        "problem_statement",
        "final_answer",
        "solution_steps",
        "hint_levels",
    }
    missing = required_keys - parsed.keys()
    if missing:
        raise ValidationException(f"Réponse LLM incomplète, clés manquantes: {missing}")
    return parsed

