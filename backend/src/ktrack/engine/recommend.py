"""下一题推荐（M5）。

策略：在"前驱已解锁"的候选里，优先补掌握度最低的知识点，同分时选难度低的题。
砍单线已定：只做"推荐下一题"，"推荐下一套题"列为 Could。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from .mastery import MasterySnapshot


@dataclass(frozen=True)
class CandidateItem:
    item_id: int
    knowledge_id: int
    difficulty: float


def prerequisite_closure(
    knowledge_id: int,
    direct_prerequisites: Mapping[int, Sequence[int]],
    _seen: frozenset[int] | None = None,
) -> set[int]:
    """沿前驱边递归取全部祖先知识点（对应 SQL 侧的 WITH RECURSIVE）。"""
    seen = set(_seen or ())
    if knowledge_id in seen:
        return set()  # 图中存在环，剪掉以免无限递归
    seen.add(knowledge_id)
    collected: set[int] = set()
    for parent in direct_prerequisites.get(knowledge_id, ()):
        if parent in seen:
            continue
        collected.add(parent)
        collected |= prerequisite_closure(parent, direct_prerequisites, frozenset(seen))
    return collected


def is_unlocked(
    knowledge_id: int,
    mastery: Mapping[int, float],
    direct_prerequisites: Mapping[int, Sequence[int]],
    unlock_threshold: float = 0.60,
) -> bool:
    return all(
        mastery.get(parent, 0.0) >= unlock_threshold
        for parent in prerequisite_closure(knowledge_id, direct_prerequisites)
    )


def recommend_next(
    snapshots: Iterable[MasterySnapshot],
    candidates: Sequence[CandidateItem],
    direct_prerequisites: Mapping[int, Sequence[int]],
    top_k: int = 3,
) -> list[CandidateItem]:
    mastery = {s.knowledge_id: s.p_know for s in snapshots}
    pool: list[tuple[float, float, int, CandidateItem]] = []
    for item in candidates:
        if not is_unlocked(item.knowledge_id, mastery, direct_prerequisites):
            continue
        pool.append((mastery.get(item.knowledge_id, 0.0), item.difficulty, item.item_id, item))
    # 掌握度低者优先；同掌握度选简单题；再同则按 item_id 保证确定性
    pool.sort(key=lambda row: (row[0], row[1], row[2]))
    return [row[3] for row in pool[:top_k]]
