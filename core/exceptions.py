"""Hiérarchie d'exceptions custom EduAgent (section 7.1).

Toute erreur métier ou technique doit hériter de `EduAgentException` afin
de permettre un traitement centralisé (logging, mapping HTTP) au niveau
de FastAPI, sans jamais laisser fuiter une exception générique Python.
"""

from __future__ import annotations


class EduAgentException(Exception):
    """Exception racine de toutes les erreurs applicatives EduAgent."""


class PedagogicalException(EduAgentException):
    """Violation d'une règle pédagogique (ex: réponse donnée trop tôt)."""


class ValidationException(EduAgentException):
    """Échec de la validation symbolique/programmatique d'un exercice."""


class LLMException(EduAgentException):
    """Échec d'un appel LLM (timeout, réponse malformée, quota)."""


class XAIFidelityError(EduAgentException):
    """Violation du principe de fidélité XAI (trace absente ou spéculative)."""


class StateVersionConflict(EduAgentException):
    """Conflit d'optimistic locking sur LearnerState.version."""


class DomainBoundaryViolation(EduAgentException):
    """Tentative d'import ou d'appel croisé entre enseignant/ et student/."""
