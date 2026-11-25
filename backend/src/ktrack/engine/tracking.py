"""Versioned BKT steps for formal submission and historical replay."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal

from .bkt import BKTParams, update_once

BKT_ALGORITHM_VERSION = "bkt-v1"
_MASTERY_SCALE = Decimal("0.0000001")


@dataclass(frozen=True)
class TrackingObservation:
    """An answered item with its persisted sequence and resolved parameter version."""

    event_seq: int
    correct: bool
    params: BKTParams
    algorithm_version: str = BKT_ALGORITHM_VERSION


def advance_mastery(
    prior: Decimal | None,
    *,
    correct: bool,
    params: BKTParams,
    algorithm_version: str = BKT_ALGORITHM_VERSION,
) -> Decimal:
    """Apply one answered observation and return the seven-place state to persist."""
    if algorithm_version != BKT_ALGORITHM_VERSION:
        raise ValueError(f"unsupported BKT algorithm version: {algorithm_version}")
    if not isinstance(correct, bool):
        raise ValueError("a BKT observation requires a boolean result")
    if prior is not None and (not prior.is_finite() or not 0 <= prior <= 1):
        raise ValueError("prior mastery must be finite and between zero and one")

    initial = params.p_init if prior is None else float(prior)
    next_mastery = Decimal(str(update_once(initial, correct, params)))
    return next_mastery.quantize(_MASTERY_SCALE, context=Context(prec=28, rounding=ROUND_HALF_UP))


def replay_observations(
    observations: Iterable[TrackingObservation], *, initial_mastery: Decimal | None = None
) -> list[Decimal]:
    """Replay one student's knowledge point in persisted event order.

    Return the state after each event, aligned to input. Exact replay needs all earlier
    observations or a known persisted state immediately preceding the first event.
    """
    mastery = initial_mastery
    last_seq = 0
    trajectory: list[Decimal] = []
    for observation in observations:
        if observation.event_seq <= last_seq:
            raise ValueError("BKT observation sequences must be positive and strictly increasing")
        last_seq = observation.event_seq
        mastery = advance_mastery(
            mastery,
            correct=observation.correct,
            params=observation.params,
            algorithm_version=observation.algorithm_version,
        )
        trajectory.append(mastery)
    return trajectory
