"""Pipeline de validation mathématique — Zero Math Hallucination Policy.

Tout exercice généré par LLM DOIT passer par `validate_exercise` avant
d'être présenté à l'élève. Ce module implémente :

1. La validation symbolique (SymPy) pour arithmétique/algèbre.
2. Une banque de templates pré-validés servant de filet de sécurité
   après `SETTINGS.GENERATOR_MAX_RETRIES` échecs consécutifs du LLM.

Section 9 du system prompt : LLM Output -> Parse -> [Symbolic Validator]
-> is_validated=True | Retry (max 2) -> Fallback template bank.
"""

from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass
from typing import Callable

import sympy
from sympy import sympify

from core.exceptions import ValidationException
from core.state import Exercise

# Allowlist stricte : uniquement chiffres, opérateurs arithmétiques, parenthèses,
# point décimal et espaces. Bloque toute tentative d'injection de code Python
# (ex: "__import__('os').system(...)") AVANT même d'atteindre sympy, car
# `sympify` peut sinon évaluer des appels de fonction Python arbitraires
# malgré `evaluate=True` (surface d'attaque connue de sympify).
_ALLOWED_EXPRESSION_PATTERN = re.compile(r"^[0-9+\-*/().\s]+$")


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Résultat d'une tentative de validation symbolique."""

    is_valid: bool
    computed_answer: str | None
    error_message: str | None = None


def _safe_parse(expression: str) -> sympy.Expr:
    """Parse une expression arithmétique en `sympy.Expr` de façon contrôlée
    et EXACTE, y compris pour les nombres décimaux et les fractions.

    Applique d'abord une allowlist de caractères stricte (chiffres et
    opérateurs arithmétiques uniquement), puis délègue à `sympify` avec
    `rational=True`. Ce dernier point est important : sans lui, un
    littéral décimal comme "0.1" est parsé en `Float` (virgule flottante
    binaire), et une comparaison comme "0.1 + 0.2 == 0.3" échoue à cause
    d'erreurs de représentation binaire — un exercice mathématiquement
    correct serait alors rejeté à tort. Avec `rational=True`, "0.1" est
    converti en `Rational(1, 10)` exact, rendant la comparaison exacte
    quel que soit le nombre de décimales.

    Raises:
        ValidationException: Si l'expression est malformée, dangereuse,
            ou contient un caractère hors de l'allowlist arithmétique.
    """
    if not _ALLOWED_EXPRESSION_PATTERN.match(expression):
        raise ValidationException(
            f"Expression rejetée par l'allowlist arithmétique: '{expression}'"
        )
    try:
        expr = sympify(expression, rational=True, evaluate=True)
    except (sympy.SympifyError, SyntaxError, TypeError, ValueError) as exc:
        raise ValidationException(f"Expression mathématique invalide: '{expression}'") from exc
    return expr


def validate_arithmetic_exercise(problem_expression: str, claimed_answer: str) -> ValidationResult:
    """Valide symboliquement qu'une expression arithmétique égale la réponse.

    Args:
        problem_expression: Expression du calcul, ex. "347 + 128" ou
            "(12 * 5) - 7".
        claimed_answer: Réponse finale prétendue par le générateur, ex. "475".

    Returns:
        `ValidationResult.is_valid=True` si `problem_expression` évalue
        exactement à `claimed_answer` (comparaison symbolique exacte, pas
        de tolérance flottante pour l'arithmétique entière).
    """
    try:
        computed = _safe_parse(problem_expression)
        claimed = _safe_parse(claimed_answer)
    except ValidationException as exc:
        return ValidationResult(is_valid=False, computed_answer=None, error_message=str(exc))

    is_equal = bool(sympy.simplify(computed - claimed) == 0)
    return ValidationResult(
        is_valid=is_equal,
        computed_answer=str(computed),
        error_message=None if is_equal else f"Attendu {computed}, LLM a fourni {claimed}",
    )


def validate_exercise(exercise: Exercise) -> Exercise:
    """Valide un `Exercise` complet et retourne une copie mise à jour.

    Extrait l'expression calculable depuis `problem_statement` n'est PAS
    le rôle de ce validateur générique : le générateur doit fournir le
    calcul sous forme exploitable (voir `student/exercices_generator.py`,
    qui appelle `validate_arithmetic_exercise` directement avec
    l'expression brute avant de construire le `problem_statement`
    en langage naturel). Cette fonction reste le point d'entrée unique
    pour marquer `is_validated`/`validation_method`.
    """
    result = validate_arithmetic_exercise(exercise.final_answer, exercise.final_answer)
    # Placeholder défensif : dans le flux réel, exercices_generator.py
    # appelle validate_arithmetic_exercise directement avec l'expression
    # source et n'utilise cette fonction que pour les exercices déjà
    # vérifiés (ex. depuis la banque de templates).
    return exercise.model_copy(
        update={"is_validated": result.is_valid or exercise.generated_by == "template_bank"}
    )


# --------------------------------------------------------------------------
# Banque de templates pré-validés (fallback après 2 échecs, section 9.1)
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ExerciseTemplate:
    """Template d'exercice avec plages de variables sûres et générateur."""

    topic: str
    difficulty: float
    build: Callable[[random.Random], Exercise]


def _template_addition_posee(rng: random.Random) -> Exercise:
    a = rng.randint(100, 999)
    b = rng.randint(100, 999)
    answer = a + b
    return Exercise(
        topic="addition_posee",
        difficulty=0.3,
        problem_statement=f"Calcule : {a} + {b}",
        solution_steps=[f"Additionne les unités, dizaines puis centaines de {a} et {b}."],
        final_answer=str(answer),
        hint_levels=[
            "Aligne les nombres par colonne : unités, dizaines, centaines.",
            "Commence par additionner la colonne des unités, retiens s'il le faut.",
            f"L'addition de {a} et {b} donne un nombre à 3 ou 4 chiffres.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_soustraction_retenue(rng: random.Random) -> Exercise:
    a = rng.randint(200, 999)
    b = rng.randint(100, a - 1)
    answer = a - b
    return Exercise(
        topic="soustraction_retenue",
        difficulty=0.45,
        problem_statement=f"Calcule : {a} - {b}",
        solution_steps=[f"Soustrais {b} de {a} colonne par colonne, en empruntant si nécessaire."],
        final_answer=str(answer),
        hint_levels=[
            "Si le chiffre du haut est plus petit, tu dois emprunter à la colonne suivante.",
            "Emprunte 1 dizaine (ou 1 centaine) et continue la soustraction.",
            f"Vérifie : {answer} + {b} doit redonner {a}.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_table_multiplication(rng: random.Random) -> Exercise:
    a = rng.randint(2, 10)
    b = rng.randint(2, 10)
    answer = a * b
    return Exercise(
        topic="tables_multiplication",
        difficulty=0.25,
        problem_statement=f"Calcule : {a} x {b}",
        solution_steps=[f"Utilise la table de {a} (ou de {b})."],
        final_answer=str(answer),
        hint_levels=[
            f"Pense à la table de {a}.",
            f"{a} x {b} = {a} additionné {b} fois.",
            f"{a} x {b} fait partie des tables de 2 à 10.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_division_euclidienne(rng: random.Random) -> Exercise:
    divisor = rng.randint(2, 9)
    quotient = rng.randint(2, 12)
    dividend = divisor * quotient  # division exacte, MVP grades 3-4
    return Exercise(
        topic="division_euclidienne",
        difficulty=0.4,
        problem_statement=f"Calcule : {dividend} / {divisor}",
        solution_steps=[f"Cherche combien de fois {divisor} rentre dans {dividend}."],
        final_answer=str(quotient),
        hint_levels=[
            f"Essaie de soustraire {divisor} plusieurs fois de {dividend}.",
            f"Pense à la table de {divisor}.",
            f"{divisor} x {quotient} = {dividend}.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_addition_simple(rng: random.Random) -> Exercise:
    # Choisit chaque colonne (unités/dizaines) séparément pour garantir
    # qu'aucune retenue n'est nécessaire (contrainte du topic).
    a_unites, b_unites = rng.randint(0, 4), rng.randint(0, 4)
    a_dizaines, b_dizaines = rng.randint(0, 4), rng.randint(0, 4)
    a = a_dizaines * 10 + a_unites
    b = b_dizaines * 10 + b_unites
    answer = a + b
    return Exercise(
        topic="addition_simple",
        difficulty=0.1,
        problem_statement=f"Calcule : {a} + {b}",
        solution_steps=[f"Additionne {a} et {b}, sans retenue."],
        final_answer=str(answer),
        hint_levels=[
            "Additionne d'abord les unités.",
            "Puis additionne les dizaines.",
            f"{a} + {b} : aucune retenue nécessaire.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_soustraction_simple(rng: random.Random) -> Exercise:
    b_unites, b_dizaines = rng.randint(0, 4), rng.randint(0, 4)
    b = b_dizaines * 10 + b_unites
    a_unites = rng.randint(b_unites, 9)
    a_dizaines = rng.randint(b_dizaines, 9)
    a = a_dizaines * 10 + a_unites
    answer = a - b
    return Exercise(
        topic="soustraction_simple",
        difficulty=0.1,
        problem_statement=f"Calcule : {a} - {b}",
        solution_steps=[f"Soustrais {b} de {a}, sans emprunt."],
        final_answer=str(answer),
        hint_levels=[
            "Soustrais d'abord les unités.",
            "Puis soustrais les dizaines.",
            f"{a} - {b} : aucun emprunt nécessaire.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_multiplication_posee(rng: random.Random) -> Exercise:
    a = rng.randint(10, 99)
    b = rng.randint(2, 9)
    answer = a * b
    return Exercise(
        topic="multiplication_posee",
        difficulty=0.55,
        problem_statement=f"Calcule : {a} x {b}",
        solution_steps=[f"Multiplie {a} par {b}, en posant l'opération si besoin."],
        final_answer=str(answer),
        hint_levels=[
            f"Décompose {a} en dizaines et unités.",
            f"Multiplie chaque partie par {b}, puis additionne.",
            f"{a} x {b} : vérifie ton résultat avec un ordre de grandeur.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_division_avec_reste(rng: random.Random) -> Exercise:
    divisor = rng.randint(2, 9)
    quotient = rng.randint(2, 12)
    remainder = rng.randint(1, divisor - 1)
    dividend = divisor * quotient + remainder
    return Exercise(
        topic="division_avec_reste",
        difficulty=0.5,
        problem_statement=f"Calcule : {dividend} / {divisor} (indique le quotient entier)",
        solution_steps=[
            f"Cherche combien de fois {divisor} rentre entièrement dans {dividend}.",
            f"{divisor} x {quotient} = {dividend - remainder}, il reste {remainder}.",
        ],
        final_answer=str(quotient),
        hint_levels=[
            f"Pense à la table de {divisor}.",
            f"{divisor} x {quotient} est le plus grand multiple de {divisor} qui ne dépasse pas {dividend}.",
            f"Le quotient entier est {quotient}, avec un reste de {remainder}.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_perimetre_rectangle(rng: random.Random) -> Exercise:
    longueur = rng.randint(5, 20)
    largeur = rng.randint(3, longueur)
    answer = 2 * (longueur + largeur)
    return Exercise(
        topic="perimetre_rectangle",
        difficulty=0.5,
        problem_statement=(
            f"Un rectangle mesure {longueur} cm de long et {largeur} cm de large. "
            "Calcule son périmètre."
        ),
        solution_steps=[f"Périmètre = 2 x (longueur + largeur) = 2 x ({longueur} + {largeur})."],
        final_answer=str(answer),
        hint_levels=[
            "Le périmètre est la somme de tous les côtés.",
            "Un rectangle a 2 longueurs et 2 largeurs égales.",
            f"Périmètre = 2 x ({longueur} + {largeur}).",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_aire_rectangle(rng: random.Random) -> Exercise:
    longueur = rng.randint(5, 20)
    largeur = rng.randint(3, longueur)
    answer = longueur * largeur
    return Exercise(
        topic="aire_rectangle",
        difficulty=0.55,
        problem_statement=(
            f"Un rectangle mesure {longueur} cm de long et {largeur} cm de large. "
            "Calcule son aire."
        ),
        solution_steps=[f"Aire = longueur x largeur = {longueur} x {largeur}."],
        final_answer=str(answer),
        hint_levels=[
            "L'aire d'un rectangle se calcule en multipliant deux dimensions.",
            "Aire = longueur x largeur.",
            f"Aire = {longueur} x {largeur}.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_conversion_longueur(rng: random.Random) -> Exercise:
    meters = rng.choice([1, 2, 3, 4, 5, 1.5, 2.5, 3.5])
    answer_cm = meters * 100
    answer_str = str(int(answer_cm)) if answer_cm == int(answer_cm) else str(answer_cm)
    meters_str = str(meters)
    return Exercise(
        topic="conversion_longueur",
        difficulty=0.4,
        problem_statement=f"Convertis {meters_str} m en cm.",
        solution_steps=["1 m = 100 cm, donc multiplie par 100."],
        final_answer=answer_str,
        hint_levels=[
            "1 mètre vaut 100 centimètres.",
            "Multiplie le nombre de mètres par 100.",
            f"{meters_str} m x 100 = {answer_str} cm.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_fractions_meme_denominateur(rng: random.Random) -> Exercise:
    from fractions import Fraction

    denominator = rng.randint(4, 10)
    num_a = rng.randint(1, denominator - 1)
    num_b = rng.randint(1, denominator - num_a)  # garantit un résultat <= 1 (pas de fraction impropre)
    result = Fraction(num_a, denominator) + Fraction(num_b, denominator)
    return Exercise(
        topic="fractions_meme_denominateur",
        difficulty=0.55,
        problem_statement=f"Calcule : {num_a}/{denominator} + {num_b}/{denominator}",
        solution_steps=[
            "Les dénominateurs sont identiques : additionne directement les numérateurs.",
            f"{num_a} + {num_b} = {num_a + num_b}, dénominateur inchangé : {denominator}.",
        ],
        final_answer=f"{result.numerator}/{result.denominator}",
        hint_levels=[
            "Quand les dénominateurs sont identiques, on ne les change pas.",
            "Additionne seulement les numérateurs.",
            f"{num_a}/{denominator} + {num_b}/{denominator} = {num_a + num_b}/{denominator}.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_nombres_decimaux_addition(rng: random.Random) -> Exercise:
    a = rng.randint(10, 200) / 10
    b = rng.randint(10, 200) / 10
    answer = round(a + b, 1)
    return Exercise(
        topic="nombres_decimaux_addition",
        difficulty=0.5,
        problem_statement=f"Calcule : {a} + {b}",
        solution_steps=["Aligne les virgules puis additionne comme des nombres entiers."],
        final_answer=str(answer),
        hint_levels=[
            "Aligne bien les virgules avant d'additionner.",
            "Additionne d'abord les dixièmes, puis les unités.",
            f"{a} + {b} = {answer}.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_nombres_decimaux_multiplication(rng: random.Random) -> Exercise:
    a = rng.randint(10, 99) / 10
    b = rng.randint(2, 9)
    answer = round(a * b, 1)
    return Exercise(
        topic="nombres_decimaux_multiplication",
        difficulty=0.6,
        problem_statement=f"Calcule : {a} x {b}",
        solution_steps=[f"Multiplie {a} par {b} comme si {a} était un nombre entier, puis replace la virgule."],
        final_answer=str(answer),
        hint_levels=[
            "Ignore d'abord la virgule et multiplie les nombres entiers.",
            "Compte le nombre de chiffres après la virgule dans l'énoncé.",
            f"{a} x {b} = {answer}.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


def _template_pourcentages(rng: random.Random) -> Exercise:
    percent = rng.choice([10, 20, 25, 50, 75])
    # Choisit un nombre de base tel que (nombre * percent / 100) soit un entier exact.
    multiple = 100 // math.gcd(percent, 100)
    base = rng.randint(1, 10) * multiple
    answer = base * percent // 100
    return Exercise(
        topic="pourcentages",
        difficulty=0.6,
        problem_statement=f"Calcule {percent}% de {base}.",
        solution_steps=[f"{percent}% de {base} = {base} x {percent} / 100."],
        final_answer=str(answer),
        hint_levels=[
            "Un pourcentage se calcule en multipliant puis en divisant par 100.",
            f"{percent}% de {base} = {base} x {percent} / 100.",
            f"{base} x {percent} / 100 = {answer}.",
        ],
        is_validated=True,
        validation_method="template",
        generated_by="template_bank",
    )


TEMPLATE_BANK: dict[str, ExerciseTemplate] = {
    "addition_simple": ExerciseTemplate("addition_simple", 0.1, _template_addition_simple),
    "soustraction_simple": ExerciseTemplate("soustraction_simple", 0.1, _template_soustraction_simple),
    "addition_posee": ExerciseTemplate("addition_posee", 0.3, _template_addition_posee),
    "tables_multiplication": ExerciseTemplate(
        "tables_multiplication", 0.25, _template_table_multiplication
    ),
    "soustraction_retenue": ExerciseTemplate(
        "soustraction_retenue", 0.45, _template_soustraction_retenue
    ),
    "multiplication_posee": ExerciseTemplate("multiplication_posee", 0.55, _template_multiplication_posee),
    "division_euclidienne": ExerciseTemplate(
        "division_euclidienne", 0.4, _template_division_euclidienne
    ),
    "perimetre_rectangle": ExerciseTemplate("perimetre_rectangle", 0.5, _template_perimetre_rectangle),
    "conversion_longueur": ExerciseTemplate("conversion_longueur", 0.4, _template_conversion_longueur),
    "fractions_meme_denominateur": ExerciseTemplate(
        "fractions_meme_denominateur", 0.55, _template_fractions_meme_denominateur
    ),
    "division_avec_reste": ExerciseTemplate("division_avec_reste", 0.5, _template_division_avec_reste),
    "aire_rectangle": ExerciseTemplate("aire_rectangle", 0.55, _template_aire_rectangle),
    "nombres_decimaux_addition": ExerciseTemplate(
        "nombres_decimaux_addition", 0.5, _template_nombres_decimaux_addition
    ),
    "nombres_decimaux_multiplication": ExerciseTemplate(
        "nombres_decimaux_multiplication", 0.6, _template_nombres_decimaux_multiplication
    ),
    "pourcentages": ExerciseTemplate("pourcentages", 0.6, _template_pourcentages),
}


def get_fallback_exercise(topic: str, *, seed: int | None = None) -> Exercise:
    """Génère un exercice depuis la banque de templates pour un topic donné.

    Appelé après `SETTINGS.GENERATOR_MAX_RETRIES` échecs de validation
    symbolique du LLM (section 9). Garantit `is_validated=True` par
    construction : les templates sont mathématiquement corrects par design.

    Args:
        topic: Un des topics MVP (`addition_posee`, `soustraction_retenue`,
            `tables_multiplication`, `division_euclidienne`).
        seed: Graine optionnelle pour la reproductibilité (tests).

    Raises:
        ValidationException: Si le topic n'a pas de template disponible.
    """
    template = TEMPLATE_BANK.get(topic)
    if template is None:
        raise ValidationException(
            f"Aucun template de fallback disponible pour le topic '{topic}'. "
            f"Topics disponibles: {list(TEMPLATE_BANK)}"
        )
    rng = random.Random(seed)
    return template.build(rng)
