"""向量化前后耗时对比：docs/06 性能分析报告的数据来源。

对比对象是同一个语义的两种实现：
    朴素版：(T, N) 双层 Python 循环
    向量化版：ktrack.engine.bkt.replay_matrix（时间维循环 + 数组运算）
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# 脚本要能免安装直跑（make data / make eval / make bench），
# 因此这批 import 必须排在 sys.path 注入之后，位置告警在此豁免。
# pylint: disable=wrong-import-position
import numpy as np  # noqa: E402

from ktrack.engine.bkt import BKTParams, replay_matrix, update_once  # noqa: E402


def replay_naive(params: BKTParams, observations: np.ndarray) -> np.ndarray:
    """优化前：逐个学生、逐步调用标量更新。"""
    t_steps, n_seqs = observations.shape
    trajectory = np.empty((t_steps + 1, n_seqs), dtype=np.float64)
    trajectory[0] = params.p_init
    for col in range(n_seqs):
        p = params.p_init
        for row in range(t_steps):
            p = update_once(p, bool(observations[row, col] > 0.5), params)
            trajectory[row + 1, col] = p
    return trajectory


def timed(
    fn: Callable[[BKTParams, np.ndarray], np.ndarray],
    params: BKTParams,
    observations: np.ndarray,
    repeats: int,
) -> tuple[float, np.ndarray]:
    best = float("inf")
    result: np.ndarray = np.empty((0, 0))
    for _ in range(repeats):
        start = time.perf_counter()
        result = fn(params, observations)
        best = min(best, time.perf_counter() - start)
    return best, result


def main() -> None:
    params = BKTParams()
    print(f"{'规模 (T × N)':>18s}{'朴素版 s':>12s}{'向量化 s':>12s}{'加速比':>10s}")
    for t_steps, n_seqs in ((200, 200), (500, 500), (1000, 1000)):
        rng = np.random.default_rng(42)
        obs = rng.integers(0, 2, size=(t_steps, n_seqs)).astype(np.float64)
        naive_time, naive_out = timed(replay_naive, params, obs, repeats=3)
        vector_time, vector_out = timed(replay_matrix, params, obs, repeats=3)
        max_diff = float(np.max(np.abs(naive_out - vector_out)))
        assert max_diff < 1e-12, f"两种实现结果不一致，最大偏差 {max_diff}"
        print(
            f"{t_steps:>7d} × {n_seqs:<8d}{naive_time:>12.4f}{vector_time:>12.4f}"
            f"{naive_time / vector_time:>9.1f}x"
        )
    print("\n一致性已校验（最大偏差 < 1e-12），加速比可直接引用进 docs/06。")


if __name__ == "__main__":
    main()
