"""M4 BKT 引擎单测。数值全部手算得出，防止实现与公式说明脱节。"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from ktrack.engine.bkt import BKTParams, posterior, predict_correct, replay_matrix, update_once

PARAMS = BKTParams(p_init=0.30, p_learn=0.20, p_guess=0.20, p_slip=0.10, p_forget=0.00)


class TestPredict:
    def test_law_of_total_probability(self) -> None:
        # P(O=1) = 0.3*0.9 + 0.7*0.2 = 0.41
        assert predict_correct(0.30, PARAMS) == pytest.approx(0.41)

    def test_monotonic_in_mastery(self) -> None:
        values = [predict_correct(p, PARAMS) for p in (0.0, 0.25, 0.5, 0.75, 1.0)]
        assert values == sorted(values)

    def test_endpoints(self) -> None:
        assert predict_correct(0.0, PARAMS) == pytest.approx(PARAMS.p_guess)
        assert predict_correct(1.0, PARAMS) == pytest.approx(1.0 - PARAMS.p_slip)


class TestPosterior:
    def test_correct_answer_hand_computed(self) -> None:
        # 0.3*0.9 / (0.3*0.9 + 0.7*0.2) = 0.27/0.41
        assert posterior(0.30, True, PARAMS) == pytest.approx(0.27 / 0.41)

    def test_wrong_answer_hand_computed(self) -> None:
        # 0.3*0.1 / (0.3*0.1 + 0.7*0.8) = 0.03/0.59
        assert posterior(0.30, False, PARAMS) == pytest.approx(0.03 / 0.59)

    def test_correct_pushes_mastery_up_wrong_pushes_down(self) -> None:
        assert posterior(0.30, True, PARAMS) > 0.30
        assert posterior(0.30, False, PARAMS) < 0.30


class TestUpdate:
    def test_hand_computed_after_correct(self) -> None:
        post = 0.27 / 0.41
        assert update_once(0.30, True, PARAMS) == pytest.approx(post + (1 - post) * 0.20)

    def test_hand_computed_after_wrong(self) -> None:
        post = 0.03 / 0.59
        assert update_once(0.30, False, PARAMS) == pytest.approx(post + (1 - post) * 0.20)

    def test_repeated_correct_saturates_at_one(self) -> None:
        p = PARAMS.p_init
        seen = [p]
        for _ in range(40):
            p = update_once(p, True, PARAMS)
            assert 0.0 <= p <= 1.0
            seen.append(p)
        assert seen == sorted(seen)
        # 连对 40 题后浮点意义下收敛到 1.0：掌握度上界闭合，不会出现 >1 的非法值
        assert seen[-1] == pytest.approx(1.0)

    def test_all_wrong_converges_downward(self) -> None:
        p = PARAMS.p_init
        for _ in range(60):
            p = update_once(p, False, PARAMS)
        assert p < 0.30

    def test_forget_term_applies(self) -> None:
        params = BKTParams(p_init=0.30, p_learn=0.20, p_guess=0.20, p_slip=0.10, p_forget=0.30)
        post = posterior(0.30, True, params)
        assert update_once(0.30, True, params) == pytest.approx(post * 0.70 + (1 - post) * 0.20)


class TestParams:
    @pytest.mark.parametrize("field", ["p_init", "p_learn", "p_guess", "p_slip", "p_forget"])
    def test_out_of_range_rejected(self, field: str) -> None:
        with pytest.raises(ValueError):
            BKTParams(**{field: 1.5})

    def test_uninformative_item_rejected(self) -> None:
        # 猜对率不低于"不滑倒"率时，作答结果无法区分掌握与否
        with pytest.raises(ValueError):
            BKTParams(p_guess=0.99, p_slip=0.02)

    def test_transfers_must_not_overshoot(self) -> None:
        # P(T)+P(F) > 1 会让更新映射不再单调
        with pytest.raises(ValueError):
            BKTParams(p_learn=0.80, p_forget=0.40)

    def test_forget_alone_is_allowed(self) -> None:
        params = BKTParams(p_learn=0.20, p_forget=0.30)
        assert params.p_learn + params.p_forget <= 1.0

    def test_from_item_maps_difficulty(self) -> None:
        easy = BKTParams.from_item(difficulty=0.1)
        hard = BKTParams.from_item(difficulty=0.9)
        assert easy.p_guess > hard.p_guess

    def test_immutable(self) -> None:
        with pytest.raises(dataclasses.FrozenInstanceError):
            PARAMS.p_learn = 0.9  # type: ignore[misc]


class TestReplayMatrix:
    def test_matches_scalar_loop(self) -> None:
        rng = np.random.default_rng(7)
        obs = rng.integers(0, 2, size=(12, 5)).astype(float)
        trajectory = replay_matrix(PARAMS, obs)
        assert trajectory.shape == (13, 5)
        for col in range(5):
            p = PARAMS.p_init
            for row in range(12):
                assert trajectory[row, col] == pytest.approx(p)
                p = update_once(p, bool(obs[row, col]), PARAMS)
            assert trajectory[12, col] == pytest.approx(p)

    def test_first_row_is_prior(self) -> None:
        obs = np.zeros((4, 3))
        assert np.allclose(replay_matrix(PARAMS, obs)[0], PARAMS.p_init)

    def test_custom_prior_vector(self) -> None:
        obs = np.ones((3, 2))
        prior = np.array([0.1, 0.9])
        out = replay_matrix(PARAMS, obs, p_init=prior)
        assert np.allclose(out[0], prior)

    def test_rejects_non_2d(self) -> None:
        with pytest.raises(ValueError):
            replay_matrix(PARAMS, np.zeros(5))

    def test_rejects_prior_shape_mismatch(self) -> None:
        with pytest.raises(ValueError):
            replay_matrix(PARAMS, np.zeros((3, 4)), p_init=np.array([0.2, 0.3]))
