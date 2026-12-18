"""Wrapper HTTP LLM — retry, timeout, sortie structurée (JSON).

Toute la logique réseau LLM est centralisée ici pour que les agents
(Generator, Assessment, XAI) restent testables via un client mocké, et
pour appliquer uniformément timeout/retry/gestion d'erreurs (section 6.2,
section 13 "Coût API LLM").

Deux fournisseurs supportés, sélectionnés via `SETTINGS.LLM_PROVIDER` :

  - **Groq** — API cloud compatible OpenAI Chat Completions, nécessite
    `GROQ_API_KEY`. Rapide (inférence LPU dédiée), bon choix par défaut
    pour une démo sans infrastructure locale.
  - **Ollama** — serveur d'inférence local, aucune clé API requise, mais
    nécessite qu'Ollama tourne (`ollama serve`) avec les modèles déjà
    téléchargés (`ollama pull <modèle>`).

La construction de requête et le parsing de réponse sont isolés dans des
fonctions pures (`_build_*_request` / `_parse_*_response`) découplées de
l'appel réseau lui-même, ce qui les rend testables sans dépendance
réseau — utile puisque ni Groq ni Ollama ne sont accessibles depuis
l'environnement de développement/CI par défaut.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from core.config import SETTINGS
from core.exceptions import LLMException

_GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"

Provider = Literal["groq", "ollama"]
ModelTier = Literal["critical", "non_critical"]


@dataclass(frozen=True, slots=True)
class LLMResponse:
    """Réponse normalisée d'un appel LLM, indépendante du fournisseur."""

    text: str
    model: str
    stop_reason: str | None


@dataclass(frozen=True, slots=True)
class _RequestSpec:
    """Requête HTTP entièrement construite, prête à être envoyée."""

    url: str
    headers: dict[str, str]
    body: dict[str, Any]


def _select_model(provider: Provider, model_tier: ModelTier) -> str:
    if provider == "groq":
        return SETTINGS.GROQ_MODEL_CRITICAL if model_tier == "critical" else SETTINGS.GROQ_MODEL_NON_CRITICAL
    return SETTINGS.OLLAMA_MODEL_CRITICAL if model_tier == "critical" else SETTINGS.OLLAMA_MODEL_NON_CRITICAL


def _build_messages(*, prompt: str, system: str | None) -> list[dict[str, str]]:
    """Construit la liste de messages au format Chat Completions (partagé
    par Groq et Ollama, tous deux compatibles avec ce schéma)."""
    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    return messages


def _build_groq_request(
    *, model: str, prompt: str, system: str | None, max_tokens: int, force_json: bool
) -> _RequestSpec:
    """Construit une requête Groq (API compatible OpenAI Chat Completions)."""
    body: dict[str, Any] = {
        "model": model,
        "messages": _build_messages(prompt=prompt, system=system),
        "max_tokens": max_tokens,
    }
    if force_json:
        # Groq (comme OpenAI) exige que le mot "JSON" apparaisse quelque
        # part dans les messages quand response_format=json_object est
        # utilisé ; le prompt-suffixe ajouté dans `complete()` le garantit.
        body["response_format"] = {"type": "json_object"}

    return _RequestSpec(
        url=_GROQ_API_URL,
        headers={
            "Authorization": f"Bearer {SETTINGS.GROQ_API_KEY}",
            "Content-Type": "application/json",
        },
        body=body,
    )


def _parse_groq_response(data: dict[str, Any]) -> LLMResponse:
    try:
        choice = data["choices"][0]
        text = choice["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMException(f"Réponse Groq malformée: {data}") from exc
    return LLMResponse(
        text=text,
        model=data.get("model", ""),
        stop_reason=choice.get("finish_reason"),
    )


def _build_ollama_request(
    *, model: str, prompt: str, system: str | None, max_tokens: int, force_json: bool
) -> _RequestSpec:
    """Construit une requête Ollama (endpoint `/api/chat`, streaming désactivé)."""
    body: dict[str, Any] = {
        "model": model,
        "messages": _build_messages(prompt=prompt, system=system),
        "stream": False,
        "options": {"num_predict": max_tokens},
    }
    if force_json:
        body["format"] = "json"  # force une sortie JSON valide côté Ollama

    base_url = SETTINGS.OLLAMA_BASE_URL.rstrip("/")
    return _RequestSpec(url=f"{base_url}/api/chat", headers={"Content-Type": "application/json"}, body=body)


def _parse_ollama_response(data: dict[str, Any]) -> LLMResponse:
    try:
        text = data["message"]["content"]
    except (KeyError, TypeError) as exc:
        raise LLMException(f"Réponse Ollama malformée: {data}") from exc
    return LLMResponse(
        text=text,
        model=data.get("model", ""),
        stop_reason="stop" if data.get("done") else None,
    )


class LLMClient:
    """Client HTTP async vers le fournisseur LLM actif (Groq ou Ollama).

    Le fournisseur est déterminé par `SETTINGS.LLM_PROVIDER` (peut être
    surchargé par instance via l'argument `provider`, utile en tests).
    """

    def __init__(
        self,
        *,
        provider: Provider | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        self._provider: Provider = provider or SETTINGS.LLM_PROVIDER  # type: ignore[assignment]
        self._timeout = timeout or SETTINGS.LLM_TIMEOUT_SECONDS
        self._max_retries = max_retries if max_retries is not None else SETTINGS.LLM_MAX_RETRIES

    async def complete(
        self,
        prompt: str,
        *,
        model_tier: ModelTier = "critical",
        max_tokens: int = 1024,
        system: str | None = None,
        force_json: bool = False,
    ) -> LLMResponse:
        """Effectue un appel LLM avec retry exponentiel simple.

        Args:
            prompt: Le message utilisateur.
            model_tier: `"critical"` (Generator, Assessment) utilise le
                modèle "fort" du fournisseur actif ; `"non_critical"`
                (hint phrasing, XAI rephrase) utilise le modèle plus
                léger/rapide.
            max_tokens: Limite de tokens de sortie.
            system: Prompt système optionnel.
            force_json: Si True, force une sortie JSON stricte (Groq:
                `response_format`, Ollama: `format="json"`) et ajoute une
                instruction explicite au prompt.

        Returns:
            `LLMResponse` normalisée, quel que soit le fournisseur.

        Raises:
            LLMException: Après épuisement des tentatives, ou sur erreur
                HTTP non transitoire (4xx hors 429), ou réponse malformée.
        """
        model = _select_model(self._provider, model_tier)
        effective_prompt = prompt
        if force_json:
            effective_prompt += "\n\nRespond ONLY with valid JSON, no preamble, no markdown fences."

        spec = self._build_request(
            model=model, prompt=effective_prompt, system=system, max_tokens=max_tokens, force_json=force_json
        )

        last_error: Exception | None = None
        for _attempt in range(self._max_retries + 1):
            try:
                return await self._send(spec)
            except httpx.HTTPStatusError as exc:
                last_error = exc
                if exc.response.status_code not in (429, 500, 502, 503, 504):
                    raise LLMException(
                        f"Erreur {self._provider} non transitoire "
                        f"({exc.response.status_code}): {exc.response.text[:300]}"
                    ) from exc
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc

        raise LLMException(
            f"Échec de l'appel {self._provider} après {self._max_retries + 1} tentatives: {last_error}"
        ) from last_error

    def _build_request(
        self, *, model: str, prompt: str, system: str | None, max_tokens: int, force_json: bool
    ) -> _RequestSpec:
        if self._provider == "groq":
            return _build_groq_request(
                model=model, prompt=prompt, system=system, max_tokens=max_tokens, force_json=force_json
            )
        return _build_ollama_request(
            model=model, prompt=prompt, system=system, max_tokens=max_tokens, force_json=force_json
        )

    async def _send(self, spec: _RequestSpec) -> LLMResponse:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(spec.url, headers=spec.headers, json=spec.body)
            response.raise_for_status()
            data = response.json()

        if self._provider == "groq":
            return _parse_groq_response(data)
        return _parse_ollama_response(data)

    @staticmethod
    def parse_json_response(raw_text: str) -> dict[str, Any]:
        """Parse une réponse LLM censée être du JSON pur.

        Retire défensivement d'éventuelles balises markdown ```json même
        si `force_json` a été demandé, car certains modèles les ajoutent
        parfois malgré l'instruction (observé notamment sur des modèles
        Ollama plus petits, moins disciplinés qu'un modèle cloud de pointe).

        Raises:
            LLMException: Si le texte n'est pas un JSON valide.
        """
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            cleaned = cleaned.removeprefix("json").strip()
        try:
            result: dict[str, Any] = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise LLMException(f"Réponse LLM non-JSON: {raw_text[:200]}") from exc
        return result
