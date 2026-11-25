"""M4 replays the same seven-place state as online BKT updates."""

from decimal import Decimal, localcontext

import pytest

from ktrack.engine.bkt import BKTParams
from ktrack.engine.tracking import TrackingObservation, advance_mastery, replay_observations


def test_first_observation_uses_parameter_prior_without_resetting_existing_zero() -> None:
    params = BKTParams()
    assert advance_mastery(None, correct=True, params=params) == Decimal("0.7268293")
    mastery = advance_mastery(Decimal("0.0000000"), correct=True, params=params)
    assert str(mastery) == "0.2000000"


def test_probability_rounds_half_up_independently_of_the_callers_decimal_context() -> None:
    params = BKTParams(p_init=0, p_learn=0.12345675)
    with localcontext() as context:
        context.prec = 3
        mastery = advance_mastery(None, correct=False, params=params)
    assert str(mastery) == "0.1234568"


def test_replay_resumes_later_events_from_the_prior_state_and_uses_their_parameters() -> None:
    first = TrackingObservation(1, True, BKTParams())
    changed_params = BKTParams(p_init=0.99, p_learn=0.15, p_guess=0.3, p_slip=0.2, p_forget=0.05)
    second = TrackingObservation(2, False, changed_params)

    assert replay_observations([first, second]) == [Decimal("0.7268293"), Decimal("0.4955073")]
    assert replay_observations([second], initial_mastery=Decimal("0.7268293")) == [
        Decimal("0.4955073")
    ]


@pytest.mark.parametrize("sequences", [(0,), (2, 1), (1, 1)])
def test_replay_rejects_nonpositive_or_unordered_event_sequences(
    sequences: tuple[int, ...],
) -> None:
    with pytest.raises(ValueError, match="strictly increasing"):
        replay_observations(TrackingObservation(seq, True, BKTParams()) for seq in sequences)


def test_replay_rejects_unknown_historical_algorithm_version() -> None:
    with pytest.raises(ValueError, match="unsupported BKT algorithm version"):
        replay_observations([TrackingObservation(1, True, BKTParams(), "bkt-unknown")])
