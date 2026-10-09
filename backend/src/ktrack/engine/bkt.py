"""BKT（Bayesian Knowledge Tracing）前向模型。

单个知识点在 t 时刻的状态是隐变量 L_t ∈ {会, 不会}，可观测变量是作答正误 O_t。
五个参数：

    p_init   P(L_0)  初始掌握概率
    p_learn  P(T)    每步"不会→会"的学习转移概率
    p_guess  P(G)    不会却答对的概率
    p_slip   P(S)    会却答错的概率
    p_forget P(F)    会→不会的遗忘概率（基础 BKT 取 0，列为 Could）

观测似然：
    P(O=1 | L=1) = 1 - p_slip
    P(O=1 | L=0) = p_guess

更新 = 贝叶斯后验 + 学习转移：
    P(L|O) = 先验 × 该观测的似然 / 观测的全概率
    P(L_t+1) = P(L|O)·(1 - p_forget) + (1 - P(L|O))·p_learn

参数取值默认来自领域先验与题目难度标签映射（确定性、无需训练），EM 估计是 stretch goal。
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

Number = float | np.floating


def _check_probability(name: str, value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} 必须在 [0,1]，当前为 {value!r}")


@dataclass(frozen=True)
class BKTParams:
    p_init: float = 0.30
    p_learn: float = 0.20
    p_guess: float = 0.20
    p_slip: float = 0.10
    p_forget: float = 0.00

    def __post_init__(self) -> None:
        for name in ("p_init", "p_learn", "p_guess", "p_slip", "p_forget"):
            _check_probability(name, getattr(self, name))
        # 判分有意义的下界：猜对概率必须显著低于不滑倒概率，否则正确作答无法区分掌握与否
        if self.p_guess >= 1.0 - self.p_slip:
            raise ValueError(
                f"p_guess({self.p_guess}) 必须小于 1-p_slip({1 - self.p_slip})，"
                "否则该题的作答结果不含掌握度信息"
            )
        # 转移概率不得互相抵消：P(L|O)=x 时下一步为 x(1-P(F))+(1-x)P(T)，
        # 该映射关于 x 递增的充要条件是 P(T)+P(F) ≤ 1；不满足则"答对反而比答错更不掌握"，
        # hypothesis 的单调不变量会立刻崩。基础 BKT 取 P(F)=0 天然满足。
        if self.p_learn + self.p_forget > 1.0:
            raise ValueError(
                f"p_learn({self.p_learn}) + p_forget({self.p_forget}) 不得超过 1，"
                "否则掌握度更新不再单调"
            )

    @classmethod
    def from_item(cls, difficulty: float, trapness: float = 0.0) -> BKTParams:
        """由题目难度与陷阱标签映射出参数：难题更靠猜、陷阱题更易滑倒。"""
        _check_probability("difficulty", difficulty)
        _check_probability("trapness", trapness)
        p_guess = round(0.30 - 0.25 * difficulty, 4)
        p_slip = round(0.05 + 0.20 * trapness, 4)
        return cls(p_init=0.30, p_learn=0.20, p_guess=p_guess, p_slip=p_slip)

    def with_learn_rate(self, p_learn: float) -> BKTParams:
        return replace(self, p_learn=p_learn)


def predict_correct(p_know: Number, params: BKTParams) -> float:
    """P(O_t = 1) = P(L)·(1-P(S)) + (1-P(L))·P(G)"""
    return float(p_know * (1.0 - params.p_slip) + (1.0 - p_know) * params.p_guess)


def posterior(p_know: float, observed_correct: bool, params: BKTParams) -> float:
    """观测后的掌握概率，不含学习转移。"""
    if observed_correct:
        hit, miss = 1.0 - params.p_slip, params.p_guess
    else:
        hit, miss = params.p_slip, 1.0 - params.p_guess
    evidence = p_know * hit + (1.0 - p_know) * miss
    if evidence == 0.0:
        # 只有 p_slip=p_guess=0 之类的极端参数会到这里；退化为保留先验
        return float(p_know)
    return float(p_know * hit / evidence)


def update_once(p_know: float, observed_correct: bool, params: BKTParams) -> float:
    """一次作答后的完整更新（后验 + 学习/遗忘转移）。"""
    post = posterior(p_know, observed_correct, params)
    return float(post * (1.0 - params.p_forget) + (1.0 - post) * params.p_learn)


def replay_matrix(
    params: BKTParams,
    observations: np.ndarray,
    p_init: np.ndarray | None = None,
) -> np.ndarray:
    """批量重放：沿时间维循环、沿学生/知识点维向量化。

    observations : (T, N) 的 0/1 矩阵，T 为作答步数，N 为并发序列条数
    p_init       : (N,) 各序列初始掌握概率，默认取 params.p_init
    返回          : (T+1, N) 掌握度轨迹，第 0 行是初始值

    这是性能剖析的主战场：朴素实现是 (T, N) 双层 Python 循环，
    此实现把内层换成 numpy 逐列运算，优化前后对比数据来自 tests/bench。
    """
    obs = np.asarray(observations, dtype=np.float64)
    if obs.ndim != 2:
        raise ValueError(f"observations 需为二维 (T, N)，当前形状 {obs.shape}")

    t_steps, n_seqs = obs.shape
    prior = (
        np.full(n_seqs, params.p_init, dtype=np.float64)
        if p_init is None
        else np.asarray(p_init, dtype=np.float64)
    )
    if prior.shape != (n_seqs,):
        raise ValueError(f"p_init 需为形状 ({n_seqs},) 的向量，当前 {prior.shape}")

    trajectory = np.empty((t_steps + 1, n_seqs), dtype=np.float64)
    trajectory[0] = prior

    # 时间维无法向量化（递归），把学生/知识点维放进 numpy 数组运算，Python 只走 T 步
    for t in range(t_steps):
        current = trajectory[t]
        correct = obs[t] == 1.0
        evidence = np.where(
            correct,
            current * (1.0 - params.p_slip) + (1.0 - current) * params.p_guess,
            current * params.p_slip + (1.0 - current) * (1.0 - params.p_guess),
        )
        numerator = np.where(
            correct,
            current * (1.0 - params.p_slip),
            current * params.p_slip,
        )
        # evidence 为 0 只出现在极端参数下，此时后验无定义，保留先验即可
        post = np.where(
            evidence > 0.0, numerator / np.where(evidence > 0.0, evidence, 1.0), current
        )
        trajectory[t + 1] = post * (1.0 - params.p_forget) + (1.0 - post) * params.p_learn

    return trajectory
