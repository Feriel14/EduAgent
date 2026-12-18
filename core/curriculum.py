"""Taxonomie du curriculum — topics organisés par domaine et niveau
scolaire (grades 1 à 6, CP à CM2), avec une séquence de progression.

Ce module est la SEULE source de vérité pour :
  - quels topics existent, et à quel(s) niveau(x) ils sont enseignés
    (`topics_for_grade`, utilisé pour choisir le topic initial d'un
    nouvel élève selon son `grade_level` — "basé sur le niveau de
    classe") ;
  - dans quel ordre un élève progresse une fois un topic maîtrisé
    (`next_topic_after_mastery`, utilisé par
    `enseignant.agent2.plan_next_objective`) ;
  - le texte d'orientation donné au LLM pour générer des exercices
    pertinents pour ce topic et ce niveau (`TopicDefinition.
    generation_guidance`, utilisé par `student.exercices_generator`) ;
  - le libellé français affiché à l'élève et à l'enseignant
    (`TopicDefinition.label_fr`), afin d'éviter toute duplication/dérive
    entre le rendu Jinja2 (`api/web_router.py`) et le JS élève
    (`api/static/js/student.js`, qui reçoit ces libellés injectés en
    JSON par `api/templates/student.html` plutôt que de les dupliquer).

Toutes les expressions générées pour ces topics restent des expressions
arithmétiques pures (chiffres, `+ - * / ( ) .`), même pour les topics à
habillage géométrie/mesures/pourcentages : la NARRATION est dans
`problem_statement`, mais le CALCUL sous-jacent (`problem_expression`)
reste toujours vérifiable par `core.validators.validate_arithmetic_exercise`
— c'est ce qui permet d'étendre la catégorisation sans jamais affaiblir
la Zero Math Hallucination Policy (section 4, 9 du system prompt).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Domain = Literal["nombres_et_calculs", "mesures_et_geometrie"]


@dataclass(frozen=True, slots=True)
class TopicDefinition:
    """Métadonnées d'un topic curriculaire."""

    topic_id: str
    domain: Domain
    label_fr: str
    grade_levels: tuple[int, ...]
    generation_guidance: str = ""


CURRICULUM: dict[str, TopicDefinition] = {
    "addition_simple": TopicDefinition(
        topic_id="addition_simple",
        domain="nombres_et_calculs",
        label_fr="Addition simple (sans retenue)",
        grade_levels=(1, 2),
        generation_guidance=(
            "Deux nombres entiers à 1 ou 2 chiffres dont l'addition ne nécessite AUCUNE "
            "retenue (choisis les chiffres de chaque colonne de sorte que leur somme "
            "reste inférieure à 10). Résultat toujours positif, jamais de nombre négatif."
        ),
    ),
    "soustraction_simple": TopicDefinition(
        topic_id="soustraction_simple",
        domain="nombres_et_calculs",
        label_fr="Soustraction simple (sans retenue)",
        grade_levels=(1, 2),
        generation_guidance=(
            "Deux nombres entiers à 1 ou 2 chiffres, le premier toujours strictement "
            "supérieur au second, soustraction ne nécessitant AUCUN emprunt (chaque "
            "chiffre du second nombre est inférieur ou égal au chiffre correspondant du "
            "premier). Résultat toujours positif."
        ),
    ),
    "addition_posee": TopicDefinition(
        topic_id="addition_posee",
        domain="nombres_et_calculs",
        label_fr="Addition posée (avec retenue)",
        grade_levels=(2, 3),
        generation_guidance=(
            "Deux nombres entiers à 3 chiffres (entre 100 et 999) dont l'addition "
            "nécessite au moins une retenue."
        ),
    ),
    "tables_multiplication": TopicDefinition(
        topic_id="tables_multiplication",
        domain="nombres_et_calculs",
        label_fr="Tables de multiplication",
        grade_levels=(2, 3),
        generation_guidance="Deux facteurs entiers entre 2 et 10 (tables de multiplication usuelles).",
    ),
    "soustraction_retenue": TopicDefinition(
        topic_id="soustraction_retenue",
        domain="nombres_et_calculs",
        label_fr="Soustraction avec retenue",
        grade_levels=(3, 4),
        generation_guidance=(
            "Deux nombres entiers à 3 chiffres, le premier strictement supérieur au "
            "second, soustraction nécessitant au moins un emprunt."
        ),
    ),
    "multiplication_posee": TopicDefinition(
        topic_id="multiplication_posee",
        domain="nombres_et_calculs",
        label_fr="Multiplication posée (nombres à 2 chiffres)",
        grade_levels=(4, 5),
        generation_guidance="Un nombre entier à 2 chiffres (10-99) multiplié par un nombre entier à 1 chiffre (2-9).",
    ),
    "division_euclidienne": TopicDefinition(
        topic_id="division_euclidienne",
        domain="nombres_et_calculs",
        label_fr="Division euclidienne (exacte)",
        grade_levels=(4, 5),
        generation_guidance=(
            "Une division EXACTE (sans reste) : choisis un diviseur entre 2 et 9 et un "
            "quotient entre 2 et 12, calcule le dividende comme leur produit."
        ),
    ),
    "perimetre_rectangle": TopicDefinition(
        topic_id="perimetre_rectangle",
        domain="mesures_et_geometrie",
        label_fr="Périmètre d'un rectangle",
        grade_levels=(4, 5),
        generation_guidance=(
            "Un rectangle de longueur et largeur entières (en cm, entre 3 et 20), "
            "problem_expression doit être la formule '2*(longueur+largeur)' avec les "
            "valeurs numériques substituées, ex. '2*(8+5)'."
        ),
    ),
    "conversion_longueur": TopicDefinition(
        topic_id="conversion_longueur",
        domain="mesures_et_geometrie",
        label_fr="Conversions d'unités de longueur",
        grade_levels=(4, 5),
        generation_guidance=(
            "Une conversion entre m/cm/mm ou km/m exprimée comme une multiplication ou "
            "division par une puissance de 10, ex. convertir 3,5 m en cm -> "
            "problem_expression='3.5*100'."
        ),
    ),
    "fractions_meme_denominateur": TopicDefinition(
        topic_id="fractions_meme_denominateur",
        domain="nombres_et_calculs",
        label_fr="Fractions de même dénominateur",
        grade_levels=(4, 5),
        generation_guidance=(
            "Addition OU soustraction de deux fractions ayant le MÊME dénominateur "
            "(entre 2 et 10), numérateurs entiers positifs, résultat final positif. "
            "Exprime problem_expression avec des fractions au format 'a/b', ex. '3/8 + 2/8'."
        ),
    ),
    "division_avec_reste": TopicDefinition(
        topic_id="division_avec_reste",
        domain="nombres_et_calculs",
        label_fr="Division avec reste",
        grade_levels=(5, 6),
        generation_guidance=(
            "Une division euclidienne AVEC reste. Choisis diviseur (2-9), quotient "
            "(2-12) et reste (1 à diviseur-1), calcule dividende = diviseur*quotient + "
            "reste. IMPORTANT pour problem_expression (doit être vérifiable exactement) : "
            "utilise la forme '(dividende - reste) / diviseur' avec les valeurs "
            "numériques substituées, ex. dividende=29, reste=1, diviseur=4 -> "
            "problem_expression='(29-1)/4' (qui vaut exactement 7 = final_answer). "
            "Mentionne le dividende complet et le reste dans problem_statement et "
            "solution_steps, mais problem_expression reste la forme "
            "'(dividende - reste) / diviseur' ci-dessus, jamais 'dividende / diviseur' seul."
        ),
    ),
    "aire_rectangle": TopicDefinition(
        topic_id="aire_rectangle",
        domain="mesures_et_geometrie",
        label_fr="Aire d'un rectangle",
        grade_levels=(5, 6),
        generation_guidance=(
            "Un rectangle de longueur et largeur entières (en cm, entre 3 et 20), "
            "problem_expression doit être 'longueur*largeur', ex. '9*6'."
        ),
    ),
    "nombres_decimaux_addition": TopicDefinition(
        topic_id="nombres_decimaux_addition",
        domain="nombres_et_calculs",
        label_fr="Addition de nombres décimaux",
        grade_levels=(5, 6),
        generation_guidance=(
            "Deux nombres décimaux avec 1 ou 2 chiffres après la virgule (ex. 12.5, "
            "3.75), notation avec un POINT décimal (pas de virgule), ex. '12.5 + 3.75'."
        ),
    ),
    "nombres_decimaux_multiplication": TopicDefinition(
        topic_id="nombres_decimaux_multiplication",
        domain="nombres_et_calculs",
        label_fr="Multiplication de nombres décimaux",
        grade_levels=(6,),
        generation_guidance=(
            "Un nombre décimal simple (1 chiffre après la virgule, ex. 4.5) multiplié "
            "par un nombre entier (2-9), notation avec un POINT décimal, ex. '4.5 * 6'."
        ),
    ),
    "pourcentages": TopicDefinition(
        topic_id="pourcentages",
        domain="nombres_et_calculs",
        label_fr="Calcul de pourcentages",
        grade_levels=(6,),
        generation_guidance=(
            "Calcul d'un pourcentage simple d'un nombre entier (10%, 20%, 25%, 50%, "
            "75% d'un nombre choisi pour que le résultat soit un entier exact). "
            "N'utilise JAMAIS le symbole '%' dans problem_expression : exprime-le "
            "comme une multiplication/division équivalente, ex. '15% de 200' -> "
            "problem_expression='200*15/100'."
        ),
    ),
}

# Ordre de progression pédagogique : un élève avance dans cette séquence,
# indépendamment de son grade_level d'inscription (un élève de CE2 qui
# maîtrise tout son niveau continue naturellement vers le suivant plutôt
# que d'être plafonné artificiellement — cf. enseignant/agent2.py).
PROGRESSION_SEQUENCE: tuple[str, ...] = (
    "addition_simple",
    "soustraction_simple",
    "addition_posee",
    "tables_multiplication",
    "soustraction_retenue",
    "multiplication_posee",
    "division_euclidienne",
    "perimetre_rectangle",
    "conversion_longueur",
    "fractions_meme_denominateur",
    "division_avec_reste",
    "aire_rectangle",
    "nombres_decimaux_addition",
    "nombres_decimaux_multiplication",
    "pourcentages",
)


def get_topic(topic_id: str) -> TopicDefinition | None:
    """Retourne la définition d'un topic, ou `None` si inconnu (topic
    hérité d'une base de données plus ancienne, par exemple)."""
    return CURRICULUM.get(topic_id)


def topics_for_grade(grade_level: int) -> list[TopicDefinition]:
    """Retourne les topics enseignés à un niveau donné, dans l'ordre de
    `PROGRESSION_SEQUENCE`."""
    return [
        CURRICULUM[topic_id]
        for topic_id in PROGRESSION_SEQUENCE
        if grade_level in CURRICULUM[topic_id].grade_levels
    ]


def initial_topic_for_grade(grade_level: int) -> str:
    """Détermine le topic de départ d'un nouvel élève selon son niveau —
    c'est le mécanisme concret de génération "basée sur le niveau de
    classe" au moment de l'inscription.

    Retourne le PREMIER topic de `PROGRESSION_SEQUENCE` éligible pour ce
    niveau. Si aucun topic n'est directement associé au niveau (ne
    devrait pas arriver pour grade_level 1-6 avec le curriculum actuel),
    retourne le tout premier topic de la séquence par défaut.
    """
    for topic_id in PROGRESSION_SEQUENCE:
        if grade_level in CURRICULUM[topic_id].grade_levels:
            return topic_id
    return PROGRESSION_SEQUENCE[0]


def next_topic_after_mastery(current_topic: str) -> str:
    """Détermine le topic suivant une fois `current_topic` maîtrisé.

    Progression strictement séquentielle le long de `PROGRESSION_SEQUENCE`.
    Si `current_topic` est le dernier de la séquence (ou un topic inconnu,
    par exemple hérité d'une ancienne configuration), reste sur place —
    il n'y a pas de topic "plus avancé" à proposer, on continue à
    renforcer la maîtrise du dernier topic disponible plutôt que d'échouer.
    """
    try:
        index = PROGRESSION_SEQUENCE.index(current_topic)
    except ValueError:
        return current_topic
    if index + 1 < len(PROGRESSION_SEQUENCE):
        return PROGRESSION_SEQUENCE[index + 1]
    return current_topic


def determine_current_topic(*, grade_level: int, mastery_by_topic: dict[str, float]) -> str:
    """Détermine le topic "actuel" d'un élève à partir de son historique
    de maîtrise complet, plutôt que de prendre un topic arbitraire.

    Utilisé par `infrastructure.repositories` pour reconstruire
    `LearnerState.current_topic` depuis la base : contrairement à un
    simple `next(iter(mastery_vector))` (qui dépend de l'ordre de
    retour SQL, non significatif pédagogiquement), cette fonction
    retourne le PREMIER topic de `PROGRESSION_SEQUENCE` que l'élève n'a
    pas encore maîtrisé (p_known < seuil de maîtrise) — c'est-à-dire
    l'endroit réel où il doit continuer.

    Args:
        grade_level: Niveau scolaire de l'élève, utilisé uniquement si
            `mastery_by_topic` est vide (aucune donnée d'apprentissage
            encore enregistrée) pour démarrer à un point pertinent pour
            ce niveau plutôt qu'au tout début du curriculum.
        mastery_by_topic: Mapping `topic_id -> p_known` reconstruit
            depuis la table `masteries`.

    Returns:
        L'identifiant du topic sur lequel l'élève doit continuer.
    """
    from core.bkt import is_mastered

    if not mastery_by_topic:
        return initial_topic_for_grade(grade_level)

    for topic_id in PROGRESSION_SEQUENCE:
        p_known = mastery_by_topic.get(topic_id, 0.0)
        if not is_mastered(p_known):
            return topic_id

    return PROGRESSION_SEQUENCE[-1]  # tout est maîtrisé : continue à renforcer le dernier topic


def all_topic_labels() -> dict[str, str]:
    """Retourne le mapping `topic_id -> label_fr` complet, destiné à être
    sérialisé en JSON et injecté côté client (`student.html` ->
    `student.js`) pour éviter toute duplication de libellés entre Python
    et JavaScript."""
    return {topic_id: definition.label_fr for topic_id, definition in CURRICULUM.items()}


def topic_label(topic_id: str) -> str:
    """Retourne le libellé français d'un topic, ou le topic_id brut si
    inconnu (filet de sécurité, ex. topic hérité d'une config plus ancienne)."""
    definition = CURRICULUM.get(topic_id)
    return definition.label_fr if definition is not None else topic_id
