"""cProfile 热点剖析：优化前（朴素双层循环）与优化后（向量化）各出一张 Top-N 表。

产出 docs/artifacts/profile-*.md，直接进 docs/06 性能分析报告。
"""

from __future__ import annotations

import cProfile
import io
import pstats
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# 脚本要能免安装直跑（make data / make eval / make bench），
# 因此这批 import 必须排在 sys.path 注入之后，位置告警在此豁免。
# pylint: disable=wrong-import-position
import numpy as np  # noqa: E402

from ktrack.engine.bkt import BKTParams, replay_matrix  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_replay import replay_naive  # noqa: E402

OUT = Path("docs/artifacts")
SCALE = (600, 600)
TOP_N = 12


def profile(
    fn: Callable[[BKTParams, np.ndarray], np.ndarray],
    params: BKTParams,
    observations: np.ndarray,
) -> tuple[str, float]:
    buffer = io.StringIO()
    profiler = cProfile.Profile()
    profiler.enable()
    profiler.runcall(fn, params, observations)
    profiler.disable()
    stats = pstats.Stats(profiler, stream=buffer)
    stats.sort_stats("cumulative").print_stats(TOP_N)
    # inlinetime 即 pstats 报表里的 tottime 列，合计等于报表头的 "in X seconds"
    total = sum(entry.inlinetime for entry in profiler.getstats())
    return buffer.getvalue(), float(total)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    params = BKTParams()
    rng = np.random.default_rng(42)
    observations = rng.integers(0, 2, size=SCALE).astype(np.float64)

    for label, fn in (("naive", replay_naive), ("vector", replay_matrix)):
        report_text, total = profile(fn, params, observations)
        path = OUT / f"profile-replay-{label}.md"
        path.write_text(
            f"# cProfile Top-{TOP_N}：replay {label} 实现\n\n"
            f"- 规模：{SCALE[0]} 步 × {SCALE[1]} 序列\n"
            f"- 剖析内耗时（pstats total_tt，各函数自身耗时之和）：{total:.3f} s\n\n"
            f"```\n{report_text}\n```\n",
            encoding="utf-8",
        )
        print(f"{label:6s} 累计 {total:7.3f} s → {path}")

    print(
        f"\n对比结论写入 {OUT}/profile-replay-naive.md 与 -vector.md；加速比数值见 `make bench`。"
    )


if __name__ == "__main__":
    main()
