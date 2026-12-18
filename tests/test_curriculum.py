"""Tests du module curriculum — sélection de topic initial, progression,
résolution du topic courant depuis un historique de maîtrise."""

from __future__ import annotations

import pytest

from core.curriculum import (
    CURRICULUM,
    PROGRESSION_SEQUENCE,
    all_topic_labels,
    determine_current_topic,
    get_topic,
    initial_topic_for_grade,
    next_topic_after_mastery,
    topics_for_grade,
)


class TestCurriculumIntegrity:
    def test_every_topic_in_sequence_exists_in_curriculum(self) -> None:
        for topic_id in PROGRESSION_SEQUENCE:
            assert topic_id in CURRICULUM

    def test_every_curriculum_entry_is_in_sequence(self) -> None:
        assert set(CURRICULUM) == set(PROGRESSION_SEQUENCE)

    def test_sequence_has_no_duplicates(self) -> None:
        assert len(PROGRESSION_SEQUENCE) == len(set(PROGRESSION_SEQUENCE))

    def test_every_grade_1_to_6_has_at_least_one_topic(self) -> None:
        for grade in range(1, 7):
            assert len(topics_for_grade(grade)) > 0, f"grade {grade} has no topics"

    def test_get_topic_returns_none_for_unknown(self) -> None:
        assert get_topic("this_topic_does_not_exist") is None

    def test_get_topic_returns_definition_for_known(self) -> None:
        definition = get_topic("addition_simple")
        assert definition is not None
        assert definition.topic_id == "addition_simple"


class TestInitialTopicForGrade:
    @pytest.mark.parametrize("grade", [1, 2, 3, 4, 5, 6])
    def test_returns_a_topic_valid_for_that_grade(self, grade: int) -> None:
        topic_id = initial_topic_for_grade(grade)
        definition = get_topic(topic_id)
        assert definition is not None
        assert grade in definition.grade_levels

    def test_grade_1_starts_at_easiest_topic(self) -> None:
        assert initial_topic_for_grade(1) == "addition_simple"

    def test_higher_grade_starts_later_in_sequence(self) -> None:
        idx_grade_1 = PROGRESSION_SEQUENCE.index(initial_topic_for_grade(1))
        idx_grade_6 = PROGRESSION_SEQUENCE.index(initial_topic_for_grade(6))
        assert idx_grade_6 > idx_grade_1


class TestNextTopicAfterMastery:
    def test_advances_to_next_in_sequence(self) -> None:
        for i in range(len(PROGRESSION_SEQUENCE) - 1):
            current = PROGRESSION_SEQUENCE[i]
            expected_next = PROGRESSION_SEQUENCE[i + 1]
            assert next_topic_after_mastery(current) == expected_next

    def test_last_topic_stays_in_place(self) -> None:
        last = PROGRESSION_SEQUENCE[-1]
        assert next_topic_after_mastery(last) == last

    def test_unknown_topic_stays_in_place(self) -> None:
        assert next_topic_after_mastery("unknown_legacy_topic") == "unknown_legacy_topic"


class TestDetermineCurrentTopic:
    def test_empty_history_uses_grade_appropriate_start(self) -> None:
        assert determine_current_topic(grade_level=6, mastery_by_topic={}) == initial_topic_for_grade(6)

    def test_returns_first_unmastered_topic_in_sequence(self) -> None:
        # Maîtrise les 3 premiers topics, le 4e ne l'est pas -> doit le retourner.
        mastery = {
            PROGRESSION_SEQUENCE[0]: 0.97,
            PROGRESSION_SEQUENCE[1]: 0.96,
            PROGRESSION_SEQUENCE[2]: 0.98,
            PROGRESSION_SEQUENCE[3]: 0.5,
        }
        result = determine_current_topic(grade_level=3, mastery_by_topic=mastery)
        assert result == PROGRESSION_SEQUENCE[3]

    def test_topic_absent_from_history_counts_as_unmastered(self) -> None:
        # Seul le premier topic a une entrée (maîtrisée) ; le second n'a
        # jamais été tenté -> doit être considéré comme le topic courant.
        mastery = {PROGRESSION_SEQUENCE[0]: 0.99}
        result = determine_current_topic(grade_level=1, mastery_by_topic=mastery)
        assert result == PROGRESSION_SEQUENCE[1]

    def test_everything_mastered_returns_last_topic(self) -> None:
        mastery = {topic_id: 0.99 for topic_id in PROGRESSION_SEQUENCE}
        result = determine_current_topic(grade_level=3, mastery_by_topic=mastery)
        assert result == PROGRESSION_SEQUENCE[-1]

    def test_ignores_topics_not_in_progression_sequence(self) -> None:
        """Une entrée de maîtrise orpheline (topic supprimé du curriculum
        depuis) ne doit pas faire planter la résolution."""
        mastery = {"some_deprecated_topic": 0.99}
        result = determine_current_topic(grade_level=2, mastery_by_topic=mastery)
        assert result in PROGRESSION_SEQUENCE


class TestTopicLabels:
    def test_all_topic_labels_covers_full_curriculum(self) -> None:
        labels = all_topic_labels()
        assert set(labels) == set(CURRICULUM)

    def test_labels_are_non_empty_strings(self) -> None:
        for label in all_topic_labels().values():
            assert isinstance(label, str)
            assert len(label) > 0
