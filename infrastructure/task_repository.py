"""Adapter SQLAlchemy pour les tâches (devoirs), créneaux de planning, et
mises à jour de profil (avatar, bio).

Même principe que `infrastructure.repositories` / `auth_repository` :
seul endroit où SQLAlchemy rencontre ces fonctionnalités.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.models import StudyBlock, Student, Task, Teacher


# --------------------------------------------------------------------------
# Tâches (devoirs)
# --------------------------------------------------------------------------


async def create_task(
    session: AsyncSession,
    *,
    student_id: UUID,
    source: str,
    title: str,
    description: str | None = None,
    topic: str | None = None,
    created_by_teacher_id: UUID | None = None,
) -> Task:
    task = Task(
        student_id=student_id,
        source=source,
        title=title,
        description=description,
        topic=topic,
        created_by_teacher_id=created_by_teacher_id,
    )
    session.add(task)
    await session.flush()
    return task


async def list_tasks_for_student(
    session: AsyncSession, student_id: UUID, *, include_completed: bool = True
) -> list[Task]:
    stmt = select(Task).where(Task.student_id == student_id).order_by(Task.created_at.desc())
    result = await session.execute(stmt)
    tasks = list(result.scalars().all())
    if not include_completed:
        tasks = [t for t in tasks if not t.is_completed]
    return tasks


async def get_task(session: AsyncSession, task_id: UUID) -> Task | None:
    return await session.get(Task, task_id)


async def set_task_completed(session: AsyncSession, task_id: UUID, *, is_completed: bool) -> Task | None:
    task = await session.get(Task, task_id)
    if task is None:
        return None
    task.is_completed = is_completed
    task.completed_at = datetime.now(UTC) if is_completed else None
    return task


async def delete_task(session: AsyncSession, task_id: UUID) -> bool:
    task = await session.get(Task, task_id)
    if task is None:
        return False
    await session.delete(task)
    return True


# --------------------------------------------------------------------------
# Créneaux de planning (StudyBlock)
# --------------------------------------------------------------------------


async def create_study_block(
    session: AsyncSession,
    *,
    student_id: UUID,
    day_of_week: int,
    start_minute: int,
    duration_minutes: int,
    topic: str | None = None,
    source: str = "student",
) -> StudyBlock:
    block = StudyBlock(
        student_id=student_id,
        day_of_week=day_of_week,
        start_minute=start_minute,
        duration_minutes=duration_minutes,
        topic=topic,
        source=source,
    )
    session.add(block)
    await session.flush()
    return block


async def list_study_blocks_for_student(session: AsyncSession, student_id: UUID) -> list[StudyBlock]:
    stmt = (
        select(StudyBlock)
        .where(StudyBlock.student_id == student_id)
        .order_by(StudyBlock.day_of_week, StudyBlock.start_minute)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def delete_study_block(session: AsyncSession, block_id: UUID) -> bool:
    block = await session.get(StudyBlock, block_id)
    if block is None:
        return False
    await session.delete(block)
    return True


async def clear_ai_study_blocks(session: AsyncSession, student_id: UUID) -> None:
    """Supprime les créneaux précédemment suggérés par l'IA avant d'en
    régénérer de nouveaux (évite l'accumulation de doublons si l'élève
    redemande une suggestion plusieurs fois)."""
    blocks = await list_study_blocks_for_student(session, student_id)
    for block in blocks:
        if block.source == "ai":
            await session.delete(block)


# --------------------------------------------------------------------------
# Profils
# --------------------------------------------------------------------------


async def update_teacher_profile(
    session: AsyncSession,
    teacher_id: UUID,
    *,
    display_name: str,
    school_name: str | None,
    bio: str | None,
) -> Teacher | None:
    teacher = await session.get(Teacher, teacher_id)
    if teacher is None:
        return None
    teacher.display_name = display_name
    teacher.school_name = school_name
    teacher.bio = bio
    return teacher


async def update_teacher_avatar(session: AsyncSession, teacher_id: UUID, *, avatar_path: str) -> None:
    teacher = await session.get(Teacher, teacher_id)
    if teacher is not None:
        teacher.avatar_path = avatar_path


async def update_student_profile(
    session: AsyncSession, student_id: UUID, *, display_alias: str, favorite_topic: str | None
) -> Student | None:
    student = await session.get(Student, student_id)
    if student is None:
        return None
    student.display_alias = display_alias
    student.favorite_topic = favorite_topic
    return student


async def update_student_avatar(session: AsyncSession, student_id: UUID, *, avatar_path: str) -> None:
    student = await session.get(Student, student_id)
    if student is not None:
        student.avatar_path = avatar_path
