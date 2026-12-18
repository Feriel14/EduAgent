"""Tests BKT — convergence, bornes, comportement en streaks (section 3, tests/test_bkt.py)."""

from __future__ import annotations

import pytest

from core.bkt import is_at_risk, is_mastered, update_mastery, update_snapshot
from core.state import MasterySnapshot


class TestUpdateMastery:
    """Tests de la fonction pure `update_mastery`."""

    def test_correct_answer_increases_mastery(self) -> None:
        result = update_mastery(
            0.3, is_correct=True, p_transit=0.1, p_slip=0.1, p_guess=0.2
        )
        assert result > 0.3

    def test_incorrect_answer_decreases_mastery_relative_to_correct(self) -> None:
        correct = update_mastery(0.5, is_correct=True, p_transit=0.1, p_slip=0.1, p_guess=0.2)
        incorrect = update_mastery(0.5, is_correct=False, p_transit=0.1, p_slip=0.1, p_guess=0.2)
        assert incorrect < correct

    def test_result_always_within_bounds(self) -> None:
        for prior in (0.0, 0.01, 0.5, 0.99, 1.0):
            for correct in (True, False):
                result = update_mastery(
                    prior, is_correct=correct, p_transit=0.1, p_slip=0.1, p_guess=0.2
                )
                assert 0.0 <= result <= 1.0

    def test_convergence_towards_mastery_with_repeated_correct_answers(self) -> None:
        """Une série de bonnes réponses doit faire converger p_known vers 1."""
        p_known = 0.3
        for _ in range(30):
            p_known = update_mastery(
                p_known, is_correct=True, p_transit=0.1, p_slip=0.1, p_guess=0.2
            )
        assert p_known > 0.95

    def test_convergence_towards_zero_with_repeated_incorrect_answers(self) -> None:
        """p_transit garantit qu'on ne descend jamais vraiment à 0, mais on
        doit rester bas si l'élève échoue systématiquement (transit faible)."""
        p_known = 0.9
        for _ in range(30):
            p_known = update_mastery(
                p_known, is_correct=False, p_transit=0.02, p_slip=0.1, p_guess=0.2
            )
        assert p_known < 0.5

    @pytest.mark.parametrize(
        "bad_kwargs",
        [
            {"prior_p_known": -0.1, "is_correct": True, "p_transit": 0.1, "p_slip": 0.1, "p_guess": 0.2},
            {"prior_p_known": 1.1, "is_correct": True, "p_transit": 0.1, "p_slip": 0.1, "p_guess": 0.2},
            {"prior_p_known": 0.5, "is_correct": True, "p_transit": -0.1, "p_slip": 0.1, "p_guess": 0.2},
        ],
    )
    def test_raises_on_out_of_bounds_params(self, bad_kwargs: dict[str, object]) -> None:
        with pytest.raises(ValueError):
            update_mastery(**bad_kwargs)  # type: ignore[arg-type]

    def test_no_division_by_zero_on_degenerate_params(self) -> None:
        """prior=0 avec p_guess=0 : denominator=0 pour une réponse correcte."""
        result = update_mastery(0.0, is_correct=True, p_transit=0.1, p_slip=0.1, p_guess=0.0)
        assert 0.0 <= result <= 1.0


class TestUpdateSnapshot:
    """Tests de l'intégration avec `MasterySnapshot` (immutabilité)."""

    def test_returns_new_instance_without_mutating_input(self) -> None:
        snapshot = MasterySnapshot(topic="addition_posee", p_known=0.3)
        updated = update_snapshot(snapshot, is_correct=True)

        assert snapshot.p_known == 0.3, "le snapshot original ne doit jamais être muté"
        assert updated.p_known != snapshot.p_known
        assert updated.topic == snapshot.topic

    def test_preserves_bkt_parameters(self) -> None:
        snapshot = MasterySnapshot(
            topic="division_euclidienne", p_known=0.5, p_transit=0.15, p_slip=0.05, p_guess=0.25
        )
        updated = update_snapshot(snapshot, is_correct=True)
        assert updated.p_transit == 0.15
        assert updated.p_slip == 0.05
        assert updated.p_guess == 0.25


class TestMasteryThresholds:
    """Tests des seuils `is_mastered` / `is_at_risk`."""

    def test_is_mastered_true_above_threshold(self) -> None:
        assert is_mastered(0.96, threshold=0.95) is True
        assert is_mastered(0.94, threshold=0.95) is False

    def test_is_at_risk_true_below_threshold(self) -> None:
        assert is_at_risk(0.3, threshold=0.4) is True
        assert is_at_risk(0.4, threshold=0.4) is False
        assert is_at_risk(0.5, threshold=0.4) is False
