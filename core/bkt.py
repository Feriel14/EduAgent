"""Bayesian Knowledge Tracing — fonctions pures (Corbett & Anderson, 1994).

RÈGLE ABSOLUE (section 13, Risk Mitigation) : le LLM ne calcule JAMAIS un
score de maîtrise. Ce module est 100% déterministe, sans effet de bord,
et ne dépend d'aucun appel réseau — ce qui le rend trivialement testable
et audit-able indépendamment du reste du système.

Modèle BKT classique à 2 nœuds (known / unknown) avec 4 paramètres par
topic : p_init, p_transit (apprentissage), p_slip (erreur malgré
maîtrise), p_guess (succès sans maîtrise).
"""

from __future__ import annotations

from core.state import MasterySnapshot


def update_mastery(
    prior_p_known: float,
    *,
    is_correct: bool,
    p_transit: float,
    p_slip: float,
    p_guess: float,
) -> float:
    """Met à jour P(known) après une observation (règle de Bayes + transit).

    Étape 1 — mise à jour bayésienne conditionnée à l'observation :
        Si correct:
            P(known | correct) = P(known) * (1 - p_slip)
                                  / [P(known)*(1-p_slip) + (1-P(known))*p_guess]
        Si incorrect:
            P(known | incorrect) = P(known) * p_slip
                                    / [P(known)*p_slip + (1-P(known))*(1-p_guess)]

    Étape 2 — application de la probabilité de transition (apprentissage
    possible même après une observation) :
        P(known)_next = P(known | obs) + (1 - P(known | obs)) * p_transit

    Args:
        prior_p_known: P(known) avant observation, dans [0, 1].
        is_correct: Si la réponse de l'élève était correcte.
        p_transit: Probabilité de transition unknown -> known.
        p_slip: Probabilité d'erreur malgré la maîtrise.
        p_guess: Probabilité de succès par chance sans maîtrise.

    Returns:
        Le nouveau P(known), toujours dans [0.0, 1.0].

    Raises:
        ValueError: Si un paramètre est hors de [0, 1].
    """
    for name, value in (
        ("prior_p_known", prior_p_known),
        ("p_transit", p_transit),
        ("p_slip", p_slip),
        ("p_guess", p_guess),
    ):
        if not (0.0 <= value <= 1.0):
            raise ValueError(f"{name} doit être dans [0.0, 1.0], reçu {value}")

    if is_correct:
        numerator = prior_p_known * (1.0 - p_slip)
        denominator = numerator + (1.0 - prior_p_known) * p_guess
    else:
        numerator = prior_p_known * p_slip
        denominator = numerator + (1.0 - prior_p_known) * (1.0 - p_guess)

    # denominator == 0 seulement si prior_p_known ∈ {0,1} avec p_slip/p_guess
    # dégénérés (0 ou 1 exacts) ; on protège contre la division par zéro en
    # conservant le posterior bayésien = prior dans ce cas limite.
    p_known_given_obs = numerator / denominator if denominator > 0.0 else prior_p_known

    p_known_next = p_known_given_obs + (1.0 - p_known_given_obs) * p_transit
    return min(1.0, max(0.0, p_known_next))


def update_snapshot(snapshot: MasterySnapshot, *, is_correct: bool) -> MasterySnapshot:
    """Applique `update_mastery` à un `MasterySnapshot` et retourne une copie.

    Ne mute jamais le snapshot d'entrée (cohérent avec `LearnerState`
    immuable).
    """
    new_p_known = update_mastery(
        snapshot.p_known,
        is_correct=is_correct,
        p_transit=snapshot.p_transit,
        p_slip=snapshot.p_slip,
        p_guess=snapshot.p_guess,
    )
    return snapshot.model_copy(update={"p_known": new_p_known})


def is_mastered(p_known: float, *, threshold: float = 0.95) -> bool:
    """Détermine si un topic est considéré comme maîtrisé (seuil configurable)."""
    return p_known >= threshold


def is_at_risk(p_known: float, *, threshold: float = 0.4) -> bool:
    """Détermine si un élève est "à risque" sur un topic (section 3, Agent1)."""
    return p_known < threshold
