"""掌握度快照：把 BKT 隐状态转成人可读的分层结论，供 M6 学情与 M5 推荐读取。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .bkt import BKTParams, predict_correct

# 阈值写死并入库到文档 05，保证前后端与答辩口径一致
LEVEL_THRESHOLDS: tuple[tuple[float, str], ...] = (
    (0.80, "熟练"),
    (0.60, "基本掌握"),
    (0.40, "不稳定"),
    (0.00, "未掌握"),
)


@dataclass(frozen=True)
class MasterySnapshot:
    knowledge_id: int
    p_know: float
    level: str
    next_p_correct: float

    @property
    def needs_practice(self) -> bool:
        return self.p_know < 0.60


def classify(p_know: float) -> str:
    for threshold, label in LEVEL_THRESHOLDS:
        if p_know >= threshold:
            return label
    return LEVEL_THRESHOLDS[-1][1]


def snapshot(
    p_know_by_kc: Mapping[int, float],
    params_by_kc: Mapping[int, BKTParams] | None = None,
) -> list[MasterySnapshot]:
    """按 knowledge_id 升序返回，保证输出确定性（评测与快照表都依赖这一点）。"""
    default = BKTParams()
    rows: list[MasterySnapshot] = []
    for knowledge_id in sorted(p_know_by_kc):
        p_know = float(p_know_by_kc[knowledge_id])
        params = (params_by_kc or {}).get(knowledge_id, default)
        rows.append(
            MasterySnapshot(
                knowledge_id=knowledge_id,
                p_know=p_know,
                level=classify(p_know),
                next_p_correct=predict_correct(p_know, params),
            )
        )
    return rows


def class_heat(
    snapshots_by_student: Mapping[int, Sequence[MasterySnapshot]],
    knowledge_ids: Sequence[int],
) -> dict[int, float]:
    """班级在给定知识点上的平均掌握度（W3 砍单线：热力图可降级为表格，数据接口不变）。"""
    wanted = set(knowledge_ids)
    totals: dict[int, list[float]] = {kc: [] for kc in wanted}
    for row_set in snapshots_by_student.values():
        for row in row_set:
            if row.knowledge_id in totals:
                totals[row.knowledge_id].append(row.p_know)
    return {kc: (sum(v) / len(v) if v else 0.0) for kc, v in totals.items()}
