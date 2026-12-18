"""Router FastAPI — tous les endpoints du domaine Enseignant.

Aucune logique métier ici (section 11.1 checklist : "Pas de logique
métier dans les routes FastAPI") : le router ne fait qu'orchestrer
dépendances -> appels agent1/agent2 -> mapping HTTP.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from enseignant.agent1 import build_class_dashboard, build_student_detail
from enseignant.agent2 import build_class_recommendations
from enseignant.schemas import ClassDashboard, ClassRecommendations, StudentDetail
from infrastructure.db import get_db_session
from infrastructure.repositories import SqlAlchemyStudentMasteryRepository

router = APIRouter(prefix="/teacher", tags=["teacher"])


@router.get("/dashboard/{class_id}", response_model=ClassDashboard)
async def get_class_dashboard(
    class_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> ClassDashboard:
    """Dashboard de classe agrégé (Agent1) — aucune PII individuelle."""
    repository = SqlAlchemyStudentMasteryRepository(session)
    return await build_class_dashboard(class_id, repository=repository)


@router.get("/student/{student_id}", response_model=StudentDetail)
async def get_student_detail(
    student_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> StudentDetail:
    """Détail par élève, avec traçabilité XAI condensée (Agent1)."""
    repository = SqlAlchemyStudentMasteryRepository(session)
    detail = await build_student_detail(student_id, repository=repository)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Élève introuvable")
    return detail


@router.get("/recommendations/{class_id}", response_model=ClassRecommendations)
async def get_class_recommendations(
    class_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> ClassRecommendations:
    """Recommandations individuelles + interventions de groupe (Agent2).

    Construit d'abord le dashboard (Agent1) puis dérive les faiblesses
    détaillées par élève pour alimenter Agent2 — jamais l'inverse, pour
    respecter la contrainte "source: données Agent1 uniquement".
    """
    repository = SqlAlchemyStudentMasteryRepository(session)
    dashboard = await build_class_dashboard(class_id, repository=repository)

    detailed_weaknesses: dict[UUID, list[str]] = {}
    for summary in dashboard.students:
        detail = await build_student_detail(summary.student_id, repository=repository)
        if detail is not None:
            detailed_weaknesses[summary.student_id] = detail.weaknesses

    return build_class_recommendations(
        class_id, dashboard=dashboard, detailed_weaknesses=detailed_weaknesses
    )
