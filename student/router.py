"""Router FastAPI — endpoints du domaine Élève (tutorat en direct).

L'identité de l'élève est dérivée du cookie de session (`api.auth`),
jamais du corps de la requête (section 7.3). Le `LearnerState` complet
reste en cache mémoire process-local pour la durée d'une session de
tutorat (à remplacer par Redis avant tout déploiement multi-worker —
section 6.1), MAIS chaque mise à jour BKT est persistée immédiatement en
base via `infrastructure.repositories.upsert_student_mastery` : c'est ce
qui permet au tableau de bord enseignant de refléter la progression
réelle des élèves.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status

from api.auth import get_student_id_from_cookie
from core.curriculum import initial_topic_for_grade
from core.exceptions import PedagogicalException
from core.state import LearnerState, StudentResponse
from infrastructure.db import session_scope
from infrastructure.repositories import (
    SqlAlchemyStudentMasteryRepository,
    ensure_learning_session,
    persist_new_events,
    upsert_student_mastery,
)
from langgraph_orchestrator import run_full_cycle
from student.schemas import AssessmentResponse, TutorRequest, TutorResponse
from student.tutor_agent import adapt_tone, build_present_response, tutor_interact_node

router = APIRouter(prefix="/student", tags=["student"])

_FALLBACK_GRADE_LEVEL = 3  # filet de sécurité si le cookie référence un student_id sans ligne en base

# Cache en mémoire process-local du LearnerState "en cours de session" —
# clé = session_id. Les mises à jour de maîtrise qu'il contient sont
# systématiquement répercutées en base (voir `_persist_mastery`) ; ce
# cache n'est donc qu'une optimisation de la boucle de tutorat en direct,
# jamais la source de vérité pour le tableau de bord enseignant.
_SESSION_STATE_CACHE: dict[UUID, LearnerState] = {}
_HINT_LEVEL_CACHE: dict[UUID, int] = {}
_PERSISTED_EVENT_COUNT: dict[UUID, int] = {}


def _require_student_id(request: Request) -> UUID:
    student_id = get_student_id_from_cookie(request)
    if student_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session élève requise. Connectez-vous via /eleve/connexion.",
        )
    return student_id


async def _get_or_create_state(*, student_id: UUID, session_id: UUID) -> LearnerState:
    """Récupère l'état de session en cache, ou le reconstruit depuis la
    base (grade_level + maîtrise persistée) au premier appel.

    DURCISSEMENT : si le `session_id` en cache appartient à un AUTRE
    élève que celui authentifié par le cookie courant, l'état en cache
    est ignoré et reconstruit depuis zéro pour le bon élève. Ce cas se
    produit typiquement sur un ordinateur partagé (salle informatique) où
    `session_id` (stocké en `localStorage`, donc persistant par
    navigateur) survit à une déconnexion/reconnexion sous un compte élève
    différent — sans cette vérification, le second élève pourrait
    hériter silencieusement de l'état pédagogique du premier."""
    existing = _SESSION_STATE_CACHE.get(session_id)
    if existing is not None and existing.student_id == student_id:
        return existing

    async with session_scope() as db_session:
        repository = SqlAlchemyStudentMasteryRepository(db_session)
        db_state = await repository.get_student_state(student_id)

    if db_state is not None:
        state = db_state
    else:
        # Filet de sécurité si le cookie référence un student_id sans
        # ligne en base (ne devrait pas arriver hors tests/débogage).
        state = LearnerState(
            student_id=student_id,
            grade_level=_FALLBACK_GRADE_LEVEL,
            current_topic=initial_topic_for_grade(_FALLBACK_GRADE_LEVEL),
        )

    _SESSION_STATE_CACHE[session_id] = state
    _HINT_LEVEL_CACHE[session_id] = 0
    _PERSISTED_EVENT_COUNT[session_id] = len(state.session_history)
    return state


async def _persist_new_trace_events(*, session_id: UUID, state: LearnerState) -> None:
    """Persiste en base les `EventTrace` ajoutés depuis le dernier appel
    (delta), pour que la traçabilité XAI survive au-delà du cache mémoire
    de la session de tutorat — c'est ce que consulte le tableau de bord
    enseignant (`build_student_detail`)."""
    already_persisted = _PERSISTED_EVENT_COUNT.get(session_id, 0)
    new_events = state.session_history[already_persisted:]
    if not new_events:
        return

    async with session_scope() as db_session:
        await ensure_learning_session(
            db_session, session_id=session_id, student_id=state.student_id, topic=state.current_topic
        )
        await persist_new_events(
            db_session, session_id=session_id, student_id=state.student_id, events=new_events
        )

    _PERSISTED_EVENT_COUNT[session_id] = len(state.session_history)


async def _persist_mastery(state: LearnerState) -> None:
    """Répercute en base la (les) maîtrise(s) mises à jour dans `state`.

    Sans cet appel après chaque évaluation, le tableau de bord enseignant
    ne verrait jamais les progrès réels des élèves — il ne lit que la
    table `masteries`, jamais le cache mémoire de session.
    """
    snapshot = state.mastery_vector.get(state.current_topic)
    if snapshot is None:
        return
    async with session_scope() as db_session:
        await upsert_student_mastery(db_session, student_id=state.student_id, snapshot=snapshot)


@router.post("/tutor", response_model=TutorResponse)
async def tutor_interaction(request: Request, payload: TutorRequest) -> TutorResponse:
    """Point d'entrée unique du tutorat : présentation, indice, ou soumission.

    - `action="request_exercise"` -> exécute le cycle complet du graphe
      jusqu'à `tutor_present` (génère + présente un nouvel exercice).
    - `action="ask_hint"` -> délègue à `tutor_interact_node` (hors-graphe,
      pas de régénération d'exercice).
    - `action="submit_answer"` -> exécute le cycle complet incluant
      `assess` + `explain`, PUIS persiste la maîtrise mise à jour en base.
    """
    student_id = _require_student_id(request)
    state = await _get_or_create_state(student_id=student_id, session_id=payload.session_id)

    if payload.action == "request_exercise":
        new_state = await run_full_cycle(state)
        _SESSION_STATE_CACHE[payload.session_id] = new_state
        _HINT_LEVEL_CACHE[payload.session_id] = 0
        await _persist_new_trace_events(session_id=payload.session_id, state=new_state)
        response = build_present_response(new_state)
        return response.model_copy(update={"session_id": payload.session_id})

    if payload.action == "ask_hint":
        try:
            new_state, response = tutor_interact_node(
                state, student_message=payload.message, requested_hint=True
            )
        except PedagogicalException as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        _SESSION_STATE_CACHE[payload.session_id] = new_state
        _HINT_LEVEL_CACHE[payload.session_id] = response.hint_level
        await _persist_new_trace_events(session_id=payload.session_id, state=new_state)
        return response.model_copy(update={"session_id": payload.session_id})

    if payload.action == "submit_answer":
        if payload.raw_answer is None or payload.time_spent_seconds is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="raw_answer et time_spent_seconds requis pour submit_answer.",
            )
        if state.last_exercise is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Aucun exercice actif : appelez d'abord action=request_exercise.",
            )
        student_response = StudentResponse(
            exercise_id=state.last_exercise.exercise_id,
            raw_answer=payload.raw_answer,
            time_spent_seconds=payload.time_spent_seconds,
            hint_level_used=_HINT_LEVEL_CACHE.get(payload.session_id, 0),
        )
        new_state = await run_full_cycle(state, student_response=student_response)
        _SESSION_STATE_CACHE[payload.session_id] = new_state
        await _persist_mastery(new_state)
        await _persist_new_trace_events(session_id=payload.session_id, state=new_state)

        is_correct = new_state.last_assessment.is_correct if new_state.last_assessment else False
        tone = adapt_tone(is_correct=is_correct, streak=0)
        explanation = new_state.last_explanation or {}
        return TutorResponse(
            session_id=payload.session_id,
            tone=tone,  # type: ignore[arg-type]
            message=explanation.get("child", "Bien joué pour avoir essayé !"),
            exercise=new_state.last_exercise,
            hint_level=_HINT_LEVEL_CACHE.get(payload.session_id, 0),
            hint_text=None,
            is_final_hint_before_answer=False,
        )

    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Action inconnue.")


@router.get("/assessment/{session_id}", response_model=AssessmentResponse)
async def get_last_assessment(request: Request, session_id: UUID) -> AssessmentResponse:
    """Retourne le dernier résultat d'évaluation pour une session donnée."""
    student_id = _require_student_id(request)

    state = _SESSION_STATE_CACHE.get(session_id)
    if (
        state is None
        or state.student_id != student_id  # ownership : voir note dans _get_or_create_state
        or state.last_assessment is None
        or state.last_exercise is None
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aucune évaluation disponible.")

    topic = state.current_topic
    snapshot = state.mastery_vector.get(topic)
    new_mastery = snapshot.p_known if snapshot else 0.0
    explanation = state.last_explanation or {}

    return AssessmentResponse(
        exercise_id=state.last_exercise.exercise_id,
        result=state.last_assessment,
        new_mastery=new_mastery,
        mastery_delta=0.0,  # calculable en conservant l'historique complet ; simplifié pour le MVP
        child_message=explanation.get("child", "Continue comme ça !"),
    )
