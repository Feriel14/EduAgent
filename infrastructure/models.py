"""ORM SQLAlchemy 2.0 (async) — Teacher, SchoolClass, Student, Mastery,
Session, Template, TopicBKTParams.

Ces modèles sont la couche de persistance ; ils sont volontairement
séparés des schémas Pydantic du domaine (`core.state`) pour respecter
l'architecture hexagonale (section 7.2) : le domaine ne connaît pas
SQLAlchemy, l'infrastructure ne fuit pas dans le domaine.

PII : `Student.username` est un identifiant de connexion choisi par
l'élève (ou son parent) — jamais nécessairement son nom réel — et n'est
JAMAIS exposé sur le tableau de bord enseignant, qui n'affiche que
`display_alias` (section 7.3, 5.2). `Teacher.email` reste strictement
côté authentification, jamais projeté dans les schémas pédagogiques.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Uuid, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base déclarative commune à tous les modèles EduAgent."""


class Teacher(Base):
    """Compte enseignant — authentification par email/mot de passe."""

    __tablename__ = "teachers"

    teacher_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    avatar_path: Mapped[str | None] = mapped_column(
        String(255), nullable=True, doc="Chemin relatif sous /static/uploads/, ex. 'teachers/<uuid>.jpg'"
    )
    bio: Mapped[str | None] = mapped_column(String(300), nullable=True)
    school_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    classes: Mapped[list["SchoolClass"]] = relationship(back_populates="teacher")


class SchoolClass(Base):
    """Classe : appartient à un enseignant, regroupe des élèves.

    `join_code` est un code court (ex. "MATH-7K3Q") communiqué par
    l'enseignant à ses élèves pour qu'ils rejoignent la classe à
    l'inscription, sans jamais manipuler l'UUID interne.
    """

    __tablename__ = "school_classes"

    class_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    teacher_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("teachers.teacher_id"), index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    grade_level: Mapped[int] = mapped_column(Integer, nullable=False)
    join_code: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    teacher: Mapped["Teacher"] = relationship(back_populates="classes")
    students: Mapped[list["Student"]] = relationship(back_populates="school_class")


class Student(Base):
    """Élève. `display_alias` (pseudonyme pédagogique) est le SEUL champ
    projeté vers le tableau de bord enseignant ; `username` sert
    uniquement à l'authentification et n'est jamais exposé côté
    enseignant."""

    __tablename__ = "students"

    student_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    class_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("school_classes.class_id"), index=True
    )
    grade_level: Mapped[int] = mapped_column(Integer, nullable=False)
    display_alias: Mapped[str] = mapped_column(
        String(50), nullable=False, doc="Pseudonyme pédagogique, jamais le nom réel"
    )
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    avatar_path: Mapped[str | None] = mapped_column(
        String(255), nullable=True, doc="Chemin relatif sous /static/uploads/, ex. 'students/<uuid>.jpg'"
    )
    favorite_topic: Mapped[str | None] = mapped_column(
        String(100), nullable=True, doc="Topic préféré déclaré par l'élève (affiché sur son profil, jamais de PII)"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    school_class: Mapped["SchoolClass"] = relationship(back_populates="students")
    masteries: Mapped[list["Mastery"]] = relationship(back_populates="student")
    sessions: Mapped[list["LearningSession"]] = relationship(back_populates="student")
    tasks: Mapped[list["Task"]] = relationship(back_populates="student")
    study_blocks: Mapped[list["StudyBlock"]] = relationship(back_populates="student")


class Mastery(Base):
    """Snapshot persistant de maîtrise BKT par (élève, topic)."""

    __tablename__ = "masteries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("students.student_id"), index=True
    )
    topic: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    p_known: Mapped[float] = mapped_column(Float, nullable=False, default=0.3)
    p_transit: Mapped[float] = mapped_column(Float, nullable=False, default=0.1)
    p_slip: Mapped[float] = mapped_column(Float, nullable=False, default=0.1)
    p_guess: Mapped[float] = mapped_column(Float, nullable=False, default=0.2)
    last_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    student: Mapped["Student"] = relationship(back_populates="masteries")


class LearningSession(Base):
    """Session d'apprentissage : conteneur pour l'event log persistant."""

    __tablename__ = "learning_sessions"

    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("students.student_id"), index=True
    )
    topic: Mapped[str] = mapped_column(String(100), nullable=False)
    state_snapshot: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        doc="Sérialisation JSON optionnelle de LearnerState (audit complet, non peuplée par défaut)",
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    student: Mapped["Student"] = relationship(back_populates="sessions")
    events: Mapped[list["EventLogEntry"]] = relationship(back_populates="session")


class EventLogEntry(Base):
    """Persistance individuelle d'un `EventTrace` — trace-based XAI, section 4.

    `student_id` est dénormalisé ici (en plus de `session_id`) pour
    permettre une lecture directe "les N derniers événements de cet
    élève, toutes sessions de tutorat confondues" sans jointure, ce qui
    est exactement ce que consulte le tableau de bord enseignant."""

    __tablename__ = "event_log_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("learning_sessions.session_id"), index=True
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("students.student_id"), index=True
    )
    agent_name: Mapped[str] = mapped_column(String(50), nullable=False)
    decision: Mapped[str] = mapped_column(String(300), nullable=False)
    reason_trace: Mapped[str] = mapped_column(String(1000), nullable=False)
    state_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    session: Mapped["LearningSession"] = relationship(back_populates="events")


class Task(Base):
    """Devoir / tâche à faire — liée à un élève, visible élève + enseignant.

    `source` distingue qui a créé la tâche : `"teacher"` (ajoutée
    manuellement par l'enseignant), `"student"` (l'élève ajoute son
    propre devoir), `"ai"` (suggestion générée par
    `student.recommendations` à partir des points faibles réels de
    l'élève, jamais inventée — voir ce module pour le principe "l'IA
    formule, les données décident")."""

    __tablename__ = "tasks"

    task_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("students.student_id"), index=True
    )
    created_by_teacher_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("teachers.teacher_id"), nullable=True
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False, doc='"teacher" | "student" | "ai"')
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    topic: Mapped[str | None] = mapped_column(String(100), nullable=True)
    is_completed: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    student: Mapped["Student"] = relationship(back_populates="tasks")


class StudyBlock(Base):
    """Créneau de planning hebdomadaire — élève seul, propre à son emploi
    du temps de révision. `source` distingue une création manuelle
    (`"student"`) d'une suggestion de répartition générée par l'IA
    (`"ai"`, voir `student.recommendations.suggest_study_plan`)."""

    __tablename__ = "study_blocks"

    block_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("students.student_id"), index=True
    )
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False, doc="0=lundi ... 6=dimanche")
    start_minute: Mapped[int] = mapped_column(Integer, nullable=False, doc="Minutes depuis 00:00, ex. 960=16h00")
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    topic: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="student", doc='"student" | "ai"')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    student: Mapped["Student"] = relationship(back_populates="study_blocks")


class ExerciseTemplateRecord(Base):
    """Template pré-validé de la banque d'exercices (section 9.1)."""

    __tablename__ = "exercise_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    difficulty: Mapped[float] = mapped_column(Float, nullable=False)
    template_expression: Mapped[str] = mapped_column(
        String(500), nullable=False, doc="Expression paramétrée, ex. '{a} + {b}'"
    )
    variable_ranges: Mapped[dict] = mapped_column(
        JSON, nullable=False, doc='ex. {"a": [100, 999], "b": [100, 999]}'
    )
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TopicBKTParams(Base):
    """Paramètres BKT ajustables par topic sans redéploiement (section 11.2)."""

    __tablename__ = "topic_bkt_params"

    topic: Mapped[str] = mapped_column(String(100), primary_key=True)
    p_init: Mapped[float] = mapped_column(Float, nullable=False, default=0.3)
    p_transit: Mapped[float] = mapped_column(Float, nullable=False, default=0.1)
    p_slip: Mapped[float] = mapped_column(Float, nullable=False, default=0.1)
    p_guess: Mapped[float] = mapped_column(Float, nullable=False, default=0.2)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
