"""hypothesis 属性测试：BKT 的数学不变量。评分点，也是实现错误的兜底网。"""

from __future__ import annotations

import numpy as np
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from ktrack.engine.bkt import BKTParams, posterior, predict_correct, replay_matrix, update_once

prob = st.floats(min_value=0.001, max_value=0.999, allow_nan=False)


@st.composite
def bkt_params(draw: st.DrawFn) -> BKTParams:
    """只在合法参数域内取样：p_guess < 1-p_slip 且 p_learn+p_forget ≤ 1。

    用取值范围直接保证约束成立，而不是 filter —— filter 会让 hypothesis
    把 __post_init__ 抛出的 ValueError 记成错误而不是丢弃样本。
    """
    p_slip = draw(st.floats(min_value=0.01, max_value=0.40, allow_nan=False))
    p_guess = draw(st.floats(min_value=0.01, max_value=0.45, allow_nan=False))
    p_learn = draw(st.floats(min_value=0.01, max_value=0.60, allow_nan=False))
    p_forget = draw(st.floats(min_value=0.0, max_value=1.0 - p_learn, allow_nan=False))
    return BKTParams(
        p_init=draw(st.floats(min_value=0.01, max_value=0.99, allow_nan=False)),
        p_learn=p_learn,
        p_guess=p_guess,
        p_slip=p_slip,
        p_forget=p_forget,
    )


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(params=bkt_params(), observed=st.booleans())
def test_update_stays_within_unit_interval(params: BKTParams, observed: bool) -> None:
    p = params.p_init
    for _ in range(5):
        p = update_once(p, observed, params)
        assert 0.0 <= p <= 1.0


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(params=bkt_params(), p_know=prob)
def test_prediction_is_a_probability(params: BKTParams, p_know: float) -> None:
    assert 0.0 <= predict_correct(p_know, params) <= 1.0


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(params=bkt_params(), p_know=prob)
def test_correct_is_more_informative_than_wrong(params: BKTParams, p_know: float) -> None:
    """同一先验下，答对后的掌握度不低于答错后 —— 这是 BKT 可解释性的根。"""
    assert update_once(p_know, True, params) >= update_once(p_know, False, params) - 1e-12


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    params=bkt_params(),
    data=st.data(),
)
def test_vectorized_replay_equals_scalar_loop(params: BKTParams, data: st.DataObject) -> None:
    t_steps = data.draw(st.integers(min_value=1, max_value=15))
    n_seqs = data.draw(st.integers(min_value=1, max_value=6))
    obs = np.array(
        [[data.draw(st.sampled_from([0.0, 1.0])) for _ in range(n_seqs)] for _ in range(t_steps)]
    )
    trajectory = replay_matrix(params, obs)
    for col in range(n_seqs):
        p = params.p_init
        for row in range(t_steps):
            assert abs(trajectory[row, col] - p) < 1e-12
            p = update_once(p, bool(obs[row, col]), params)
        assert abs(trajectory[t_steps, col] - p) < 1e-12


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(params=bkt_params(), p_know=prob)
def test_correct_posterior_never_below_prior(params: BKTParams, p_know: float) -> None:
    """后验层面：答对绝不降低掌握度。此性质只依赖 p_guess < 1-p_slip。"""
    assert posterior(p_know, True, params) >= p_know - 1e-12
    assert posterior(p_know, False, params) <= p_know + 1e-12


@settings(max_examples=80, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    p_init=prob,
    p_learn=st.floats(min_value=0.01, max_value=0.60, allow_nan=False),
    p_guess=st.floats(min_value=0.01, max_value=0.45, allow_nan=False),
    p_slip=st.floats(min_value=0.01, max_value=0.40, allow_nan=False),
)
def test_all_correct_trajectory_is_monotone_without_forgetting(
    p_init: float, p_learn: float, p_guess: float, p_slip: float
) -> None:
    """基础 BKT（P(F)=0）连做对，掌握度轨迹单调不降。

    注意这条性质在 P(F)>0 时不成立：遗忘项会把高掌握度往下拉，
    所以不能对全部参数域断言它 —— 这是模型的固有行为，不是实现 bug。
    """
    params = BKTParams(p_init=p_init, p_learn=p_learn, p_guess=p_guess, p_slip=p_slip, p_forget=0.0)
    p = params.p_init
    previous = p
    for _ in range(20):
        p = update_once(p, True, params)
        assert p >= previous - 1e-12
        assert 0.0 <= p <= 1.0
        previous = p


@settings(max_examples=80, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(params=bkt_params())
def test_forgetting_keeps_mastery_bounded_below_one(params: BKTParams) -> None:
    """有实际量级的遗忘项时，连做对也冲不到 1.0 —— 上界由 P(F) 压住。

    P(F) 小到 1e-28 这个量级时，浮点意义下不动点仍是 1.0，所以只对
    P(F) ≥ 0.05 断言严格小于 1；这不是实现缺陷，是数值精度决定的。
    """
    p = params.p_init
    for _ in range(60):
        p = update_once(p, True, params)
    assert p <= 1.0
    if params.p_forget >= 0.05:
        assert p < 1.0
