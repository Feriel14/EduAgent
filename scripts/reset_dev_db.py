"""Réinitialise la base de données de développement — DROP puis CREATE de
toutes les tables EduAgent.

À utiliser uniquement en développement, typiquement après avoir modifié
un modèle SQLAlchemy dans `infrastructure/models.py` : ce projet n'a pas
encore Alembic (voir README, section "Limitations connues"), donc
`infrastructure.db.init_models()` ne fait que CREATE TABLE IF NOT EXISTS
— il n'altère JAMAIS une table existante. Si un modèle gagne une nouvelle
colonne, la table existante en base reste dans son ancien état et toute
requête la référençant échoue avec une erreur du type
"column X does not exist".

Usage :
    python -m scripts.reset_dev_db          # demande confirmation
    python -m scripts.reset_dev_db --yes     # sans confirmation (CI/scripts)

Refuse de s'exécuter si EDUAGENT_ENV != "development", par sécurité.
"""

from __future__ import annotations

import asyncio
import sys

from core.config import SETTINGS
from infrastructure.db import build_engine
from infrastructure.models import Base


async def reset_database() -> None:
    if SETTINGS.ENV != "development":
        print(
            f"Refus : EDUAGENT_ENV='{SETTINGS.ENV}' (attendu 'development'). "
            "Ce script est destructif et n'est autorisé qu'en développement.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    engine = build_engine()
    async with engine.begin() as conn:
        print("Suppression des tables existantes...")
        await conn.run_sync(Base.metadata.drop_all)
        print("Recréation des tables depuis les modèles actuels...")
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()
    print("Base de données réinitialisée avec succès.")


def main() -> None:
    if "--yes" not in sys.argv:
        answer = input(
            f"Ceci va SUPPRIMER toutes les données de '{SETTINGS.DATABASE_URL}'. "
            "Continuer ? [y/N] "
        )
        if answer.strip().lower() not in ("y", "yes", "o", "oui"):
            print("Annulé.")
            return
    asyncio.run(reset_database())


if __name__ == "__main__":
    main()
