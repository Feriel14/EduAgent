"""Tests validation — pass, fail, fallback (section 3, tests/test_validators.py)."""

from __future__ import annotations

import re

import pytest

from core.exceptions import ValidationException
from core.validators import (
    TEMPLATE_BANK,
    get_fallback_exercise,
    validate_arithmetic_exercise,
)


class TestValidateArithmeticExercise:
    """Cas PASS : le LLM a fourni une réponse correcte."""

    @pytest.mark.parametrize(
        ("expression", "answer"),
        [
            ("347 + 128", "475"),
            ("900 - 356", "544"),
            ("7 * 8", "56"),
            ("144 / 12", "12"),
            ("(12 * 5) - 7", "53"),
        ],
    )
    def test_valid_expressions_pass(self, expression: str, answer: str) -> None:
        result = validate_arithmetic_exercise(expression, answer)
        assert result.is_valid is True
        assert result.error_message is None

    def test_computed_answer_matches_expression(self) -> None:
        result = validate_arithmetic_exercise("15 + 27", "42")
        assert result.computed_answer == "42"


class TestValidateArithmeticExerciseFailures:
    """Cas FAIL : le LLM a halluciné une réponse fausse."""

    @pytest.mark.parametrize(
        ("expression", "wrong_answer", "correct_answer"),
        [
            ("347 + 128", "476", "475"),  # off by one — hallucination classique
            ("900 - 356", "545", "544"),
            ("7 * 8", "54", "56"),
            ("100 / 4", "26", "25"),
        ],
    )
    def test_llm_hallucinated_answer_is_rejected(
        self, expression: str, wrong_answer: str, correct_answer: str
    ) -> None:
        result = validate_arithmetic_exercise(expression, wrong_answer)
        assert result.is_valid is False
        assert result.computed_answer == correct_answer

    def test_malformed_expression_returns_invalid_not_exception(self) -> None:
        """Une expression malformée doit être un échec de validation propre,
        pas une exception qui remonte jusqu'à l'élève."""
        result = validate_arithmetic_exercise("this is not math", "42")
        assert result.is_valid is False
        assert result.error_message is not None

    def test_rejects_code_injection_attempt(self) -> None:
        """Le parseur SymPy contrôlé ne doit pas exécuter de code arbitraire."""
        result = validate_arithmetic_exercise("__import__('os').system('echo hi')", "0")
        assert result.is_valid is False


class TestFallbackTemplateBank:
    """Cas FALLBACK : bascule vers la banque de templates après échecs LLM."""

    @pytest.mark.parametrize("topic", list(TEMPLATE_BANK.keys()))
    def test_fallback_exercise_is_always_validated(self, topic: str) -> None:
        exercise = get_fallback_exercise(topic, seed=42)
        assert exercise.is_validated is True
        assert exercise.validation_method == "template"
        assert exercise.generated_by == "template_bank"

    def test_fallback_exercise_answer_is_mathematically_correct(self) -> None:
        exercise = get_fallback_exercise("addition_posee", seed=7)
        # Extrait l'expression du problem_statement généré par le template.
        expression = exercise.problem_statement.replace("Calcule : ", "")
        result = validate_arithmetic_exercise(expression, exercise.final_answer)
        assert result.is_valid is True

    def test_fallback_is_reproducible_with_seed(self) -> None:
        ex1 = get_fallback_exercise("tables_multiplication", seed=123)
        ex2 = get_fallback_exercise("tables_multiplication", seed=123)
        assert ex1.problem_statement == ex2.problem_statement
        assert ex1.final_answer == ex2.final_answer

    def test_unknown_topic_raises_validation_exception(self) -> None:
        with pytest.raises(ValidationException):
            get_fallback_exercise("topic_qui_n_existe_pas")

    def test_division_euclidienne_is_always_exact(self) -> None:
        """MVP grades 3-4 : pas de reste, division exacte uniquement."""
        for seed in range(20):
            exercise = get_fallback_exercise("division_euclidienne", seed=seed)
            expression = exercise.problem_statement.replace("Calcule : ", "")
            result = validate_arithmetic_exercise(expression, exercise.final_answer)
            assert result.is_valid is True


class TestNewCurriculumTemplates:
    """Vérification indépendante des 11 nouveaux templates (grades 1-6,
    domaines nombres_et_calculs / mesures_et_geometrie). Chaque test
    recalcule la réponse attendue par une voie DIFFÉRENTE de celle du
    template (regex sur le texte affiché + recalcul Python natif), pour
    détecter une erreur d'implémentation du template lui-même, pas
    seulement vérifier qu'il "prétend" être validé."""

    def test_addition_simple_never_requires_carrying(self) -> None:
        pattern = re.compile(r"Calcule : (\d+) \+ (\d+)")
        for seed in range(100):
            ex = get_fallback_exercise("addition_simple", seed=seed)
            a, b = (int(x) for x in pattern.match(ex.problem_statement).groups())
            assert (a % 10) + (b % 10) < 10, f"unites carry: {a}+{b}"
            assert (a // 10) + (b // 10) < 10, f"dizaines carry: {a}+{b}"
            assert int(ex.final_answer) == a + b

    def test_soustraction_simple_never_requires_borrowing(self) -> None:
        pattern = re.compile(r"Calcule : (\d+) - (\d+)")
        for seed in range(100):
            ex = get_fallback_exercise("soustraction_simple", seed=seed)
            a, b = (int(x) for x in pattern.match(ex.problem_statement).groups())
            assert a >= b
            assert (a % 10) >= (b % 10), f"unites borrow: {a}-{b}"
            assert (a // 10) >= (b // 10), f"dizaines borrow: {a}-{b}"
            assert int(ex.final_answer) == a - b

    def test_multiplication_posee_ranges_and_answer(self) -> None:
        pattern = re.compile(r"Calcule : (\d+) x (\d+)")
        for seed in range(100):
            ex = get_fallback_exercise("multiplication_posee", seed=seed)
            a, b = (int(x) for x in pattern.match(ex.problem_statement).groups())
            assert 10 <= a <= 99
            assert 2 <= b <= 9
            assert int(ex.final_answer) == a * b

    def test_division_avec_reste_quotient_is_exact_floor_division(self) -> None:
        pattern = re.compile(r"Calcule : (\d+) / (\d+)")
        for seed in range(100):
            ex = get_fallback_exercise("division_avec_reste", seed=seed)
            dividend, divisor = (int(x) for x in pattern.match(ex.problem_statement).groups())
            # Recalcul totalement indépendant via l'opérateur Python natif.
            assert int(ex.final_answer) == dividend // divisor
            assert dividend % divisor != 0, "le reste doit toujours être non nul pour ce topic"

    def test_perimetre_rectangle_formula(self) -> None:
        pattern = re.compile(r"(\d+) cm de long et (\d+) cm de large")
        for seed in range(100):
            ex = get_fallback_exercise("perimetre_rectangle", seed=seed)
            longueur, largeur = (int(x) for x in pattern.search(ex.problem_statement).groups())
            assert int(ex.final_answer) == 2 * (longueur + largeur)

    def test_aire_rectangle_formula(self) -> None:
        pattern = re.compile(r"(\d+) cm de long et (\d+) cm de large")
        for seed in range(100):
            ex = get_fallback_exercise("aire_rectangle", seed=seed)
            longueur, largeur = (int(x) for x in pattern.search(ex.problem_statement).groups())
            assert int(ex.final_answer) == longueur * largeur

    def test_conversion_longueur_multiplies_by_100(self) -> None:
        pattern = re.compile(r"Convertis ([\d.]+) m en cm")
        for seed in range(100):
            ex = get_fallback_exercise("conversion_longueur", seed=seed)
            meters = float(pattern.search(ex.problem_statement).group(1))
            assert float(ex.final_answer) == pytest.approx(meters * 100)

    def test_fractions_meme_denominateur_via_independent_fraction_math(self) -> None:
        from fractions import Fraction

        pattern = re.compile(r"Calcule : (\d+)/(\d+) \+ (\d+)/(\d+)")
        for seed in range(100):
            ex = get_fallback_exercise("fractions_meme_denominateur", seed=seed)
            num_a, denom_a, num_b, denom_b = (
                int(x) for x in pattern.match(ex.problem_statement).groups()
            )
            assert denom_a == denom_b, "le topic exige un dénominateur commun"
            expected = Fraction(num_a, denom_a) + Fraction(num_b, denom_b)
            got = Fraction(ex.final_answer)
            assert got == expected

    def test_nombres_decimaux_addition_via_independent_recompute(self) -> None:
        pattern = re.compile(r"Calcule : ([\d.]+) \+ ([\d.]+)")
        for seed in range(100):
            ex = get_fallback_exercise("nombres_decimaux_addition", seed=seed)
            a, b = (float(x) for x in pattern.match(ex.problem_statement).groups())
            assert float(ex.final_answer) == pytest.approx(round(a + b, 1))

    def test_nombres_decimaux_multiplication_via_independent_recompute(self) -> None:
        pattern = re.compile(r"Calcule : ([\d.]+) x (\d+)")
        for seed in range(100):
            ex = get_fallback_exercise("nombres_decimaux_multiplication", seed=seed)
            a, b = pattern.match(ex.problem_statement).groups()
            a, b = float(a), int(b)
            assert float(ex.final_answer) == pytest.approx(round(a * b, 1))

    def test_pourcentages_are_always_exact_integers(self) -> None:
        pattern = re.compile(r"Calcule (\d+)% de (\d+)")
        for seed in range(100):
            ex = get_fallback_exercise("pourcentages", seed=seed)
            percent, base = (int(x) for x in pattern.match(ex.problem_statement).groups())
            assert (base * percent) % 100 == 0, "le pourcentage doit toujours donner un entier exact"
            assert int(ex.final_answer) == base * percent // 100

    def test_all_new_templates_symbolically_reconstructible(self) -> None:
        """Pour les topics à shape 'Calcule : X op Y', revalide aussi via
        le validateur symbolique lui-même (protection contre une
        régression dans `validate_arithmetic_exercise` en plus du
        template)."""
        simple_shape_topics = [
            "addition_simple",
            "soustraction_simple",
            "multiplication_posee",
            "fractions_meme_denominateur",
        ]
        for topic in simple_shape_topics:
            for seed in range(20):
                ex = get_fallback_exercise(topic, seed=seed)
                expression = ex.problem_statement.replace("Calcule : ", "").replace(" x ", " * ")
                result = validate_arithmetic_exercise(expression, ex.final_answer)
                assert result.is_valid is True, f"{topic} seed={seed}: {expression} != {ex.final_answer}"

    def test_every_curriculum_topic_has_a_template(self) -> None:
        """Garantit qu'aucun topic du curriculum n'est orphelin de fallback
        — sans ça, un topic pourrait échouer silencieusement en
        production si le LLM est indisponible pour ce topic précis."""
        from core.curriculum import CURRICULUM

        missing = set(CURRICULUM) - set(TEMPLATE_BANK)
        assert not missing, f"Topics du curriculum sans template de fallback: {missing}"
