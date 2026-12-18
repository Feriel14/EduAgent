"""Tests du client LLM — construction de requête et parsing de réponse
pour Groq et Ollama, sans appel réseau réel (aucun des deux fournisseurs
n'est accessible depuis l'environnement de test)."""

from __future__ import annotations

import pytest

from core.exceptions import LLMException
from infrastructure.llm_client import (
    LLMClient,
    _build_groq_request,
    _build_ollama_request,
    _parse_groq_response,
    _parse_ollama_response,
)


class TestGroqRequest:
    def test_builds_correct_url_and_auth_header(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from core.config import SETTINGS

        monkeypatch.setattr(SETTINGS, "GROQ_API_KEY", "gsk_test_key")
        spec = _build_groq_request(
            model="llama-3.3-70b-versatile", prompt="2+2?", system=None, max_tokens=100, force_json=False
        )
        assert spec.url == "https://api.groq.com/openai/v1/chat/completions"
        assert spec.headers["Authorization"] == "Bearer gsk_test_key"

    def test_includes_system_message_when_provided(self) -> None:
        spec = _build_groq_request(
            model="m", prompt="hello", system="You are helpful.", max_tokens=50, force_json=False
        )
        assert spec.body["messages"][0] == {"role": "system", "content": "You are helpful."}
        assert spec.body["messages"][1] == {"role": "user", "content": "hello"}

    def test_omits_system_message_when_absent(self) -> None:
        spec = _build_groq_request(model="m", prompt="hello", system=None, max_tokens=50, force_json=False)
        assert len(spec.body["messages"]) == 1
        assert spec.body["messages"][0]["role"] == "user"

    def test_force_json_sets_response_format(self) -> None:
        spec = _build_groq_request(model="m", prompt="hello", system=None, max_tokens=50, force_json=True)
        assert spec.body["response_format"] == {"type": "json_object"}

    def test_no_response_format_when_not_forced(self) -> None:
        spec = _build_groq_request(model="m", prompt="hello", system=None, max_tokens=50, force_json=False)
        assert "response_format" not in spec.body


class TestGroqResponseParsing:
    def test_parses_valid_response(self) -> None:
        data = {
            "model": "llama-3.3-70b-versatile",
            "choices": [{"message": {"content": "42"}, "finish_reason": "stop"}],
        }
        result = _parse_groq_response(data)
        assert result.text == "42"
        assert result.model == "llama-3.3-70b-versatile"
        assert result.stop_reason == "stop"

    def test_raises_on_malformed_response(self) -> None:
        with pytest.raises(LLMException):
            _parse_groq_response({"unexpected": "shape"})

    def test_raises_on_empty_choices(self) -> None:
        with pytest.raises(LLMException):
            _parse_groq_response({"choices": []})


class TestOllamaRequest:
    def test_builds_correct_url_from_base_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from core.config import SETTINGS

        monkeypatch.setattr(SETTINGS, "OLLAMA_BASE_URL", "http://localhost:11434")
        spec = _build_ollama_request(
            model="llama3.1:8b", prompt="2+2?", system=None, max_tokens=100, force_json=False
        )
        assert spec.url == "http://localhost:11434/api/chat"

    def test_strips_trailing_slash_from_base_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from core.config import SETTINGS

        monkeypatch.setattr(SETTINGS, "OLLAMA_BASE_URL", "http://localhost:11434/")
        spec = _build_ollama_request(model="m", prompt="p", system=None, max_tokens=10, force_json=False)
        assert spec.url == "http://localhost:11434/api/chat"

    def test_disables_streaming(self) -> None:
        spec = _build_ollama_request(model="m", prompt="p", system=None, max_tokens=10, force_json=False)
        assert spec.body["stream"] is False

    def test_force_json_sets_format_field(self) -> None:
        spec = _build_ollama_request(model="m", prompt="p", system=None, max_tokens=10, force_json=True)
        assert spec.body["format"] == "json"

    def test_no_format_field_when_not_forced(self) -> None:
        spec = _build_ollama_request(model="m", prompt="p", system=None, max_tokens=10, force_json=False)
        assert "format" not in spec.body

    def test_max_tokens_maps_to_num_predict(self) -> None:
        spec = _build_ollama_request(model="m", prompt="p", system=None, max_tokens=512, force_json=False)
        assert spec.body["options"]["num_predict"] == 512


class TestOllamaResponseParsing:
    def test_parses_valid_response(self) -> None:
        data = {"model": "llama3.1:8b", "message": {"content": "42"}, "done": True}
        result = _parse_ollama_response(data)
        assert result.text == "42"
        assert result.model == "llama3.1:8b"
        assert result.stop_reason == "stop"

    def test_stop_reason_none_when_not_done(self) -> None:
        data = {"model": "llama3.1:8b", "message": {"content": "partial"}, "done": False}
        result = _parse_ollama_response(data)
        assert result.stop_reason is None

    def test_raises_on_malformed_response(self) -> None:
        with pytest.raises(LLMException):
            _parse_ollama_response({"unexpected": "shape"})


class TestLLMClientProviderSelection:
    def test_defaults_to_settings_provider(self) -> None:
        client = LLMClient()
        assert client._provider in ("groq", "ollama")

    def test_explicit_provider_overrides_settings(self) -> None:
        client = LLMClient(provider="ollama")
        assert client._provider == "ollama"
        client2 = LLMClient(provider="groq")
        assert client2._provider == "groq"

    def test_build_request_dispatches_to_correct_provider(self) -> None:
        groq_client = LLMClient(provider="groq")
        spec = groq_client._build_request(
            model="m", prompt="p", system=None, max_tokens=10, force_json=False
        )
        assert "groq.com" in spec.url

        ollama_client = LLMClient(provider="ollama")
        spec = ollama_client._build_request(
            model="m", prompt="p", system=None, max_tokens=10, force_json=False
        )
        assert "/api/chat" in spec.url


class TestParseJsonResponse:
    def test_parses_clean_json(self) -> None:
        result = LLMClient.parse_json_response('{"a": 1}')
        assert result == {"a": 1}

    def test_strips_markdown_fences(self) -> None:
        result = LLMClient.parse_json_response('```json\n{"a": 1}\n```')
        assert result == {"a": 1}

    def test_raises_on_invalid_json(self) -> None:
        with pytest.raises(LLMException):
            LLMClient.parse_json_response("not json at all")
