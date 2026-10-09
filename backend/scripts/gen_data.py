"""生成合成作答序列到 data/（数据文件不入库，本脚本入库）。

四个用途共用这一份生成器：种子数据、单测、模型评测、JMeter 压测数据源。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# 脚本要能免安装直跑（make data / make eval / make bench），
# 因此这批 import 必须排在 sys.path 注入之后，位置告警在此豁免。
# pylint: disable=wrong-import-position
import numpy as np  # noqa: E402

from ktrack.engine.dataset import SyntheticConfig, generate  # noqa: E402

OUT = Path("data")


def main() -> None:
    config = SyntheticConfig()
    ds = generate(config)
    OUT.mkdir(parents=True, exist_ok=True)

    np.savez_compressed(
        OUT / "synthetic_sequences.npz",
        item_id=ds.item_id,
        knowledge_id=ds.knowledge_id,
        difficulty=ds.difficulty,
        correct=ds.correct,
        latent_p_know=ds.latent_p_know,
    )

    rows, cols = ds.correct.shape  # rows = 作答步数 T，cols = 学生数 N
    lines = ["step,student_index,item_id,knowledge_id,difficulty,correct"]
    for row in range(rows):
        for col in range(cols):
            lines.append(
                f"{row},{col},{ds.item_id[row, col]},{ds.knowledge_id[row, col]},"
                f"{ds.difficulty[row, col]:.4f},{int(ds.correct[row, col])}"
            )
    (OUT / "attempts.csv").write_text("\n".join(lines) + "\n", encoding="utf-8-sig")

    print(f"已生成 {cols} 名学生 × {rows} 步 = {rows * cols} 条作答")
    n_items = config.n_knowledge * config.items_per_knowledge
    print(f"正确率 {ds.correct.mean():.3f}，知识点 {config.n_knowledge} 个，题目 {n_items} 道")
    print(f"输出：{OUT / 'synthetic_sequences.npz'}、{OUT / 'attempts.csv'}")


if __name__ == "__main__":
    main()
