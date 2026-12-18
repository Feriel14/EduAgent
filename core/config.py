"""Configuration immuable de l'application EduAgent.

Toutes les constantes pédagogiques (BKT, ZPD) et techniques (sécurité, LLM)
sont centralisées ici et chargées depuis l'environnement. Aucune valeur
magique ne doit apparaître ailleurs dans le code.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class BKTDefaults(BaseSettings):
    """Paramètres BKT par défaut (Corbett & Anderson, 1994).

    Ces valeurs sont des défauts globaux ; chaque topic peut les
    surcharger via `infrastructure.models.TopicBKTParams` sans
    redéploiement (cf. section 11.2 du system prompt).
    """

    P_INIT: float = Field(default=0.3, ge=0.0, le=1.0)
    P_TRANSIT: float = Field(default=0.1, ge=0.0, le=1.0)
    P_SLIP: float = Field(default=0.1, ge=0.0, le=1.0)
    P_GUESS: float = Field(default=0.2, ge=0.0, le=1.0)


class Settings(BaseSettings):
    """Paramètres globaux immuables de l'application."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="EDUAGENT_", extra="ignore")

    # --- Application ---
    APP_NAME: str = "EduAgent"
    ENV: str = "development"
    DEBUG: bool = False

    # --- Sécurité ---
    JWT_SECRET_KEY: str = Field(default="CHANGE_ME_IN_PRODUCTION")
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    SESSION_COOKIE_MAX_AGE_SECONDS: int = 60 * 60 * 12  # 12h — session web enseignant/élève
    STUDENT_SESSION_COOKIE_NAME: str = "eduagent_student_session"
    TEACHER_SESSION_COOKIE_NAME: str = "eduagent_teacher_session"

    # --- Base de données ---
    # SQLite par défaut — fonctionne immédiatement sans serveur à installer
    # ni lancer (bon pour un premier essai local). PostgreSQL reste
    # recommandé en production/déploiement réel : voir docker-compose.yml
    # ou .env.example pour basculer via EDUAGENT_DATABASE_URL.
    DATABASE_URL: str = "sqlite+aiosqlite:///./eduagent_dev.db"
    REDIS_URL: str = "redis://localhost:6379/0"

    # --- LLM ---
    # Fournisseur actif : "groq" (cloud, clé API requise) ou "ollama" (local,
    # aucune clé requise — juste une instance Ollama qui tourne). Un seul
    # fournisseur actif à la fois ; changer de fournisseur ne nécessite que
    # de changer EDUAGENT_LLM_PROVIDER, aucun code à modifier.
    LLM_PROVIDER: str = Field(default="groq", pattern="^(groq|ollama)$")
    LLM_TIMEOUT_SECONDS: float = 15.0
    LLM_MAX_RETRIES: int = 2

    # Groq (API compatible OpenAI Chat Completions — https://console.groq.com)
    GROQ_API_KEY: str = Field(default="")
    GROQ_MODEL_CRITICAL: str = "llama-3.3-70b-versatile"  # Generator, Assessment
    GROQ_MODEL_NON_CRITICAL: str = "llama-3.1-8b-instant"  # hint phrasing, XAI rephrasing
    # NOTE: le catalogue de modèles Groq évolue régulièrement (dépréciations
    # fréquentes) ; vérifier les IDs actuels sur https://console.groq.com/docs/models
    # si le fournisseur renvoie une erreur "model not found".

    # Ollama (local — https://ollama.com, aucune clé API)
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL_CRITICAL: str = "llama3.1:70b"
    OLLAMA_MODEL_NON_CRITICAL: str = "llama3.1:8b"
    # NOTE: les modèles doivent être téléchargés au préalable côté serveur
    # Ollama : `ollama pull llama3.1:70b` (et/ou la variante 8b).

    # --- Pédagogie : ZPD ---
    ZPD_LOWER_MARGIN: float = 0.15
    ZPD_UPPER_MARGIN: float = 0.25

    # --- Pédagogie : BKT ---
    BKT: BKTDefaults = Field(default_factory=BKTDefaults)

    # --- Risque élève ---
    AT_RISK_MASTERY_THRESHOLD: float = 0.4

    # --- Tutorat ---
    MAX_HINT_LEVELS: int = 3
    GENERATOR_MAX_RETRIES: int = 2

    # NOTE: le curriculum complet (topics, niveaux, domaines, progression)
    # vit désormais dans `core/curriculum.py`, plus dans ces settings.


@lru_cache
def get_settings() -> Settings:
    """Retourne l'instance singleton des settings (mise en cache)."""
    return Settings()


SETTINGS = get_settings()
