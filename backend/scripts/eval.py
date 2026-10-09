"""`make eval` —— 一条命令重现模型评测表与图。

产出：
    docs/artifacts/eval-bkt-vs-baseline.csv   答辩核心对比表
    docs/artifacts/eval-sensitivity.csv       参数敏感性（P(T) 扫描）
    docs/artifacts/eval-learning-curves.png   掌握度估计 vs 生成侧真值
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# 脚本要能免安装直跑（make data / make eval / make bench），
# 因此这批 import 必须排在 sys.path 注入之后，位置告警在此豁免。
# pylint: disable=wrong-import-position
import matplotlib

matplotlib.use("Agg")  # 无显示环境（CI、服务器）也能出图
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from ktrack.engine.bkt import BKTParams, replay_matrix  # noqa: E402
from ktrack.engine.dataset import SyntheticConfig, estimate_params, generate  # noqa: E402
from ktrack.engine.evaluate import compare_models, write_eval_csv  # noqa: E402

OUT = Path("docs/artifacts")


def sensitivity_rows(observations: np.ndarray, difficulties: np.ndarray) -> list[dict[str, object]]:
    """扫 P(T)：证明"BKT 优于基线"不是靠手调某一个参数凑出来的。"""
    base = estimate_params(difficulties)
    rows: list[dict[str, object]] = []
    for p_learn in (0.05, 0.10, 0.15, 0.20, 0.30, 0.40):
        bkt = next(
            r
            for r in compare_models(observations, params=base.with_learn_rate(p_learn))
            if r.model == "BKT"
        )
        rows.append(
            {"p_learn": p_learn, "auc": bkt.auc, "rmse": bkt.rmse, "log_loss": bkt.log_loss}
        )
    return rows


def plot_curves(observations: np.ndarray, latent: np.ndarray, params: BKTParams) -> None:
    trajectory = replay_matrix(params, observations)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
    for student in (0, 1, 2):
        axes[0].plot(trajectory[:, student], marker="o", label=f"student {student}")
        axes[1].plot(latent[:, student], linestyle="--", label=f"student {student}")
    axes[0].set_title("BKT estimated P(L)")
    axes[1].set_title("Generator ground truth")
    for ax in axes:
        ax.set_xlabel("answer step")
        ax.set_ylim(0.0, 1.0)
        ax.legend(fontsize=8)
    axes[0].set_ylabel("mastery probability")
    fig.tight_layout()
    fig.savefig(OUT / "eval-learning-curves.png", dpi=130)
    plt.close(fig)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    config = SyntheticConfig()
    ds = generate(config)
    params = estimate_params(ds.difficulty)

    rows = compare_models(ds.correct, params=params)
    write_eval_csv(rows, OUT / "eval-bkt-vs-baseline.csv")

    print(
        f"合成数据：{config.n_students} 名学生 × {config.n_steps} 步，正确率 {ds.correct.mean():.3f}"
    )
    print(f"估参：{params}")
    print(f"{'模型':22s}{'AUC':>9s}{'RMSE':>9s}{'LogLoss':>10s}{'样本数':>9s}")
    for row in rows:
        print(f"{row.model:22s}{row.auc:9.4f}{row.rmse:9.4f}{row.log_loss:10.4f}{row.n_samples:9d}")

    print(
        f"\n结论：BKT 相对朴素基线 AUC {rows[0].auc - rows[1].auc:+.4f}，RMSE {rows[0].rmse - rows[1].rmse:+.4f}"
    )

    sens = sensitivity_rows(ds.correct, ds.difficulty)
    lines = ["p_learn,auc,rmse,log_loss"]
    lines += [f"{r['p_learn']},{r['auc']},{r['rmse']},{r['log_loss']}" for r in sens]
    (OUT / "eval-sensitivity.csv").write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    print("\nP(T) 敏感性：")
    for r in sens:
        print(f"  p_learn={r['p_learn']:<5} AUC={r['auc']}")

    plot_curves(ds.correct, ds.latent_p_know, params)
    print(f"\n表与图已写入 {OUT}/")


if __name__ == "__main__":
    main()
