"""Tests des recommandations IA — allocation déterministe + repli LLM."""

from __future__ import annotations

import pytest

from core.exceptions import LLMException
from infrastructure.llm_client import LLMClient
from student.recommendations import (
    suggest_homework_tasks,
    suggest_study_plan,
    suggest_study_plan_note,
)


class _FailingLLMClient(LLMClient):
    """Simule une indisponibilité totale du LLM (clé absente, réseau down)."""

    async def complete(self, *args, **kwargs):  # type: ignore[override]
        raise LLMException("simulated outage")


class TestSuggestStudyPlan:
    """Fonction pure — testée sans aucun mock réseau."""

    def test_empty_weaknesses_returns_empty_plan(self) -> None:
        assert suggest_study_plan([]) == []

    def test_one_weak_topic_produces_one_block(self) -> None:
        blocks = suggest_study_plan(["addition_simple"])
        assert len(blocks) == 1
        assert blocks[0].topic == "addition_simple"
        assert blocks[0].duration_minutes > 0

    def test_never_exceeds_three_blocks(self) -> None:
        many_topics = [f"topic_{i}" for i in range(10)]
        blocks = suggest_study_plan(many_topics)
        assert len(blocks) <= 3

    def test_respects_weekly_budget(self) -> None:
        blocks = suggest_study_plan(["a", "b", "c"], weekly_budget_minutes=20)
        # Avec un budget de 20 min et des blocs de 20 min, un seul bloc possible.
        assert len(blocks) == 1

    def test_blocks_use_distinct_days_when_multiple_topics(self) -> None:
        blocks = suggest_study_plan(["a", "b", "c"])
        days = {b.day_of_week for b in blocks}
        assert len(days) == len(blocks), "chaque topic devrait avoir un jour distinct"

    def test_all_start_minutes_within_valid_range(self) -> None:
        blocks = suggest_study_plan(["a", "b", "c"])
        for b in blocks:
            assert 0 <= b.start_minute < 24 * 60
            assert 0 <= b.day_of_week <= 6


class TestSuggestHomeworkTasks:
    @pytest.mark.asyncio
    async def test_empty_weaknesses_returns_empty_list(self) -> None:
        result = await suggest_homework_tasks([], llm_client=_FailingLLMClient())
        assert result == []

    @pytest.mark.asyncio
    async def test_falls_back_to_deterministic_description_on_llm_failure(self) -> None:
        result = await suggest_homework_tasks(["addition_simple"], llm_client=_FailingLLMClient())
        assert len(result) == 1
        assert result[0].topic == "addition_simple"
        assert "Addition simple" in result[0].title
        assert len(result[0].description) > 0

    @pytest.mark.asyncio
    async def test_caps_at_three_tasks(self) -> None:
        many_topics = ["addition_simple", "soustraction_simple", "addition_posee", "tables_multiplication"]
        result = await suggest_homework_tasks(many_topics, llm_client=_FailingLLMClient())
        assert len(result) == 3

    @pytest.mark.asyncio
    async def test_uses_llm_description_when_available(self) -> None:
        import json

        class _WorkingLLMClient(LLMClient):
            async def complete(self, prompt, **kwargs):  # type: ignore[override]
                from infrastructure.llm_client import LLMResponse

                return LLMResponse(
                    text=json.dumps({"descriptions": ["Essaie 5 exercices amusants aujourd'hui !"]}),
                    model="test-model",
                    stop_reason="stop",
                )

        result = await suggest_homework_tasks(["addition_simple"], llm_client=_WorkingLLMClient())
        assert result[0].description == "Essaie 5 exercices amusants aujourd'hui !"

    @pytest.mark.asyncio
    async def test_falls_back_when_llm_returns_wrong_count(self) -> None:
        import json

        class _MismatchedLLMClient(LLMClient):
            async def complete(self, prompt, **kwargs):  # type: ignore[override]
                from infrastructure.llm_client import LLMResponse

                return LLMResponse(
                    text=json.dumps({"descriptions": ["only one"]}),
                    model="test-model",
                    stop_reason="stop",
                )

        result = await suggest_homework_tasks(
            ["addition_simple", "soustraction_simple"], llm_client=_MismatchedLLMClient()
        )
        assert len(result) == 2
        # Doit être retombé sur la description déterministe pour les deux.
        assert "renforcer tes acquis" in result[0].description


class TestSuggestStudyPlanNote:
    @pytest.mark.asyncio
    async def test_empty_weaknesses_returns_encouraging_default(self) -> None:
        note = await suggest_study_plan_note([], llm_client=_FailingLLMClient())
        assert len(note) > 0

    @pytest.mark.asyncio
    async def test_falls_back_on_llm_failure(self) -> None:
        note = await suggest_study_plan_note(["addition_simple"], llm_client=_FailingLLMClient())
        assert "Addition simple" in note
