"""模型评测：BKT vs 朴素基线，产出答辩核心对比表。

评测协议（写进 docs/05，任何人照此可重算）：
    对每个学生序列，第 t 步用 o_0..o_{t-1} 预测 o_t；t=0 时无历史，
    BKT 用先验 P(L0) 换算，基线用拉普拉斯平滑的 0.5。两者都是"无信息起点"，公平。
    把所有 (预测概率, 真实 0/1) 汇总后计算 AUC 与 RMSE。

一条命令复现：`make eval`
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, fields
from pathlib import Path

import numpy as np

from .bkt import BKTParams, predict_correct, update_once

# 预测器统一签名：吃单个学生的 0/1 序列，吐 (预测, 标签)
Predictor = Callable[..., tuple[np.ndarray, np.ndarray]]


@dataclass(frozen=True)
class EvalRow:
    model: str
    auc: float
    rmse: float
    log_loss: float
    n_samples: int
    params: str


def _average_ranks(values: np.ndarray) -> np.ndarray:
    """并列取平均秩，保证 AUC 在有大量相同预测值时仍然正确。"""
    order = np.argsort(values, kind="stable")
    ranks = np.empty(values.size, dtype=np.float64)
    i = 0
    while i < values.size:
        j = i
        while j + 1 < values.size and values[order[j + 1]] == values[order[i]]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def roc_auc(y_true: Sequence[int] | np.ndarray, y_score: Sequence[float] | np.ndarray) -> float:
    y = np.asarray(y_true, dtype=np.float64)
    s = np.asarray(y_score, dtype=np.float64)
    n_pos = int(y.sum())
    n_neg = int(y.size - n_pos)
    if n_pos == 0 or n_neg == 0:
        raise ValueError("AUC 需要正负样本都存在")
    rank_sum_pos = float(_average_ranks(s)[y > 0.5].sum())
    return (rank_sum_pos - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def rmse(y_true: Sequence[float] | np.ndarray, y_pred: Sequence[float] | np.ndarray) -> float:
    y = np.asarray(y_true, dtype=np.float64)
    p = np.asarray(y_pred, dtype=np.float64)
    return float(np.sqrt(np.mean((y - p) ** 2)))


def log_loss(
    y_true: Sequence[float] | np.ndarray, y_pred: Sequence[float] | np.ndarray, eps: float = 1e-9
) -> float:
    y = np.asarray(y_true, dtype=np.float64)
    p = np.clip(np.asarray(y_pred, dtype=np.float64), eps, 1.0 - eps)
    return float(-np.mean(y * np.log(p) + (1.0 - y) * np.log(1.0 - p)))


def bkt_predictions(observations: np.ndarray, params: BKTParams) -> tuple[np.ndarray, np.ndarray]:
    """返回 (预测, 标签)。第 0 步用先验预测，因此每一步都被计分。"""
    obs = np.asarray(observations, dtype=np.float64)
    preds: list[float] = []
    p_know = params.p_init
    for o in obs:
        preds.append(predict_correct(p_know, params))
        p_know = update_once(p_know, bool(o > 0.5), params)
    return np.asarray(preds), obs


def baseline_predictions(
    observations: np.ndarray, window: int = 5
) -> tuple[np.ndarray, np.ndarray]:
    """朴素基线：滑动窗口正确率 + 拉普拉斯平滑。答辩时用它证明 BKT 不是玄学。

    首步无历史，平滑后为 0.5 —— 与 BKT 的先验预测同样是"无信息起点"，公平。
    """
    obs = np.asarray(observations, dtype=np.float64)
    preds: list[float] = []
    for i in range(obs.size):
        history = obs[max(0, i - window) : i]
        preds.append(float((history.sum() + 1.0) / (history.size + 2.0)))
    return np.asarray(preds), obs


def _flatten(
    model_fn: Predictor, sequences: np.ndarray, **kwargs: object
) -> tuple[np.ndarray, np.ndarray]:
    all_pred: list[np.ndarray] = []
    all_label: list[np.ndarray] = []
    for col in range(sequences.shape[1]):
        pred, label = model_fn(sequences[:, col], **kwargs)
        all_pred.append(pred)
        all_label.append(label)
    return np.concatenate(all_pred), np.concatenate(all_label)


def compare_models(
    observations: np.ndarray,
    params: BKTParams | None = None,
    window: int = 5,
) -> list[EvalRow]:
    params = params or BKTParams()
    bkt_pred, labels = _flatten(bkt_predictions, observations, params=params)
    base_pred, _ = _flatten(baseline_predictions, observations, window=window)
    if bkt_pred.size != base_pred.size:
        raise AssertionError("两个模型的可比样本数不一致，评测协议被破坏")
    return [
        EvalRow(
            model="BKT",
            auc=round(roc_auc(labels, bkt_pred), 4),
            rmse=round(rmse(labels, bkt_pred), 4),
            log_loss=round(log_loss(labels, bkt_pred), 4),
            n_samples=int(labels.size),
            params=f"{params}",
        ),
        EvalRow(
            model=f"滑动窗口基线(w={window})",
            auc=round(roc_auc(labels, base_pred), 4),
            rmse=round(rmse(labels, base_pred), 4),
            log_loss=round(log_loss(labels, base_pred), 4),
            n_samples=int(labels.size),
            params=f"window={window}, laplace",
        ),
    ]


def write_eval_csv(rows: Iterable[EvalRow], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=[f.name for f in fields(EvalRow)])
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))
    return path
