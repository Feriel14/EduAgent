"""AsyncSession PostgreSQL + dependency injection FastAPI.

Aucune dépendance externe (LLM, DB) n'est hardcodée dans les agents :
tout transite par injection de dépendance FastAPI via `get_db_session`
(section 11.2, "Les dépendances externes sont injectées, pas hardcodées").
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from core.config import SETTINGS


def build_engine(database_url: str | None = None) -> AsyncEngine:
    """Construit l'engine async SQLAlchemy.

    Isolé dans une fonction (plutôt qu'un singleton module-level construit
    à l'import) pour rester testable : les tests peuvent injecter une URL
    SQLite/PostgreSQL de test sans dépendre de l'environnement global.
    """
    return create_async_engine(
        database_url or SETTINGS.DATABASE_URL,
        echo=SETTINGS.DEBUG,
        pool_pre_ping=True,
    )


_engine: AsyncEngine = build_engine()
_session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=_engine, expire_on_commit=False, autoflush=False
)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Dépendance FastAPI : fournit une `AsyncSession` scoped à la requête."""
    async with _session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


@asynccontextmanager
async def session_scope() -> AsyncGenerator[AsyncSession, None]:
    """Context manager pour usage hors requête HTTP (scripts, tests, workers)."""
    async with _session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_models() -> None:
    """Crée les tables (dev/test uniquement — Alembic gère la prod)."""
    from infrastructure.models import Base

    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
