"""合成作答序列生成器（5.3 数据来源）。

一个生成器喂四个用途：种子数据、单元测试、模型评测、JMeter 压测。
固定随机种子 ⇒ 任何人在任何机器上得到逐位相同的数据，这是"文档可复现"的地基。
数据文件不入库，`make data` 秒级重生成。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .bkt import BKTParams


@dataclass(frozen=True)
class SyntheticConfig:
    n_students: int = 200
    n_knowledge: int = 24
    items_per_knowledge: int = 6
    n_steps: int = 30
    seed: int = 20261006
    # 生成侧真值参数，与估参侧故意取不同值，避免"自己考自己"的假高分
    true_p_learn: float = 0.25
    true_p_forget: float = 0.0
    ability_spread: float = 0.15


@dataclass(frozen=True)
class SyntheticDataset:
    config: SyntheticConfig
    item_id: np.ndarray = field(repr=False)  # (T, N) 题号
    knowledge_id: np.ndarray = field(repr=False)  # (T, N) 题所属知识点
    difficulty: np.ndarray = field(repr=False)  # (T, N)
    correct: np.ndarray = field(repr=False)  # (T, N) 0/1
    latent_p_know: np.ndarray = field(repr=False)  # (T+1, N) 生成侧真值，仅用于自检
    prerequisites: dict[int, list[int]] = field(repr=False)  # 知识点 → 直接前驱

    @property
    def shape(self) -> tuple[int, int]:
        return self.correct.shape


def build_knowledge_tree(n_knowledge: int, branching: int = 3) -> dict[int, list[int]]:
    """扁平编号 + 前驱邻接表；根节点无前置。"""
    prerequisites: dict[int, list[int]] = {}
    for kc in range(n_knowledge):
        prerequisites[kc] = [] if kc == 0 else [(kc - 1) // branching]
    return prerequisites


def _item_bank(config: SyntheticConfig, rng: np.random.Generator) -> np.ndarray:
    """题库：每个知识点若干题，难度均匀铺开。返回 题目编号 → 难度。"""
    return rng.uniform(0.05, 0.95, size=config.n_knowledge * config.items_per_knowledge)


def _ability_rates(
    config: SyntheticConfig, rng: np.random.Generator
) -> tuple[np.ndarray, np.ndarray]:
    """学生能力：影响学习转移与滑倒率，让不同学生对同一题给出不同结果。"""
    ability = rng.normal(0.0, config.ability_spread, size=config.n_students)
    p_learn = np.clip(config.true_p_learn + ability * 0.05, 0.02, 0.60)
    p_slip = np.clip(0.10 - ability * 0.05, 0.01, 0.40)
    return p_learn, p_slip


def _practice_path(config: SyntheticConfig, rng: np.random.Generator) -> np.ndarray:
    """练习路径：沿知识树拓扑序推进，保证前驱先于后继被练到。返回 (T, N) 知识点编号。"""
    progress = rng.integers(0, 4, size=config.n_students)
    offsets = np.arange(config.n_steps)[:, None] + progress[None, :]
    return np.clip(offsets, 0, config.n_knowledge - 1)


def _simulate_answers(
    config: SyntheticConfig,
    difficulty: np.ndarray,
    p_learn: np.ndarray,
    p_slip: np.ndarray,
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray]:
    """逐步生成作答并推进生成侧真值掌握度。返回 (真值轨迹 (T+1,N), 作答 0/1 (T,N))。"""
    n_steps, n_students = difficulty.shape
    latent = np.empty((n_steps + 1, n_students), dtype=np.float64)
    latent[0] = 0.25
    correct = np.empty((n_steps, n_students), dtype=np.float64)

    for t in range(n_steps):
        p_know = latent[t]
        guess = np.clip(0.35 - 0.30 * difficulty[t], 0.02, 0.45)
        p_right = p_know * (1.0 - p_slip) + (1.0 - p_know) * guess
        observed = (rng.random(n_students) < p_right).astype(np.float64)
        correct[t] = observed
        # 答错时学习概率减半：错也可能带来信息，但弱于做对
        learn_now = np.where(observed > 0.5, p_learn, p_learn * 0.5)
        latent[t + 1] = np.clip(
            (p_know + (1.0 - p_know) * learn_now) * (1.0 - config.true_p_forget), 0.0, 1.0
        )

    return latent, correct


def generate(config: SyntheticConfig | None = None) -> SyntheticDataset:
    config = config or SyntheticConfig()
    rng = np.random.default_rng(config.seed)

    difficulty_of_item = _item_bank(config, rng)
    p_learn, p_slip = _ability_rates(config, rng)
    knowledge_id = _practice_path(config, rng)
    item_idx = rng.integers(0, config.items_per_knowledge, size=knowledge_id.shape)
    item_id = knowledge_id * config.items_per_knowledge + item_idx
    difficulty = difficulty_of_item[item_id]
    latent, correct = _simulate_answers(config, difficulty, p_learn, p_slip, rng)

    return SyntheticDataset(
        config=config,
        item_id=item_id,
        knowledge_id=knowledge_id,
        difficulty=difficulty,
        correct=correct,
        latent_p_know=latent,
        prerequisites=build_knowledge_tree(config.n_knowledge),
    )


def estimate_params(difficulty_grid: np.ndarray) -> BKTParams:
    """估参侧入口：由难度标签映射出统一先验参数（与生成侧参数刻意不同）。"""
    mean_difficulty = float(np.mean(difficulty_grid))
    return BKTParams.from_item(difficulty=mean_difficulty, trapness=0.15)
