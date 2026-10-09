"""合成数据生成器、掌握度快照与推荐排序。"""

from __future__ import annotations

import numpy as np
import pytest

from ktrack.engine.bkt import BKTParams
from ktrack.engine.dataset import SyntheticConfig, build_knowledge_tree, generate
from ktrack.engine.mastery import MasterySnapshot, class_heat, classify, snapshot
from ktrack.engine.recommend import CandidateItem, is_unlocked, prerequisite_closure, recommend_next


class TestSyntheticData:
    def test_same_seed_is_bitwise_identical(self) -> None:
        a, b = generate(), generate()
        assert np.array_equal(a.correct, b.correct)
        assert np.array_equal(a.item_id, b.item_id)

    def test_different_seed_changes_data(self) -> None:
        a = generate(SyntheticConfig(seed=1))
        b = generate(SyntheticConfig(seed=2))
        assert not np.array_equal(a.correct, b.correct)

    def test_shape_and_domain(self) -> None:
        ds = generate(SyntheticConfig(n_students=15, n_steps=9, n_knowledge=6))
        assert ds.correct.shape == (9, 15)
        assert set(np.unique(ds.correct)) <= {0.0, 1.0}
        assert ds.difficulty.min() >= 0.0 and ds.difficulty.max() <= 1.0

    def test_items_are_valid_ids(self) -> None:
        ds = generate()
        assert ds.item_id.min() >= 0
        assert ds.item_id.max() < ds.config.n_knowledge * ds.config.items_per_knowledge

    def test_latent_mastery_is_bounded(self) -> None:
        ds = generate()
        assert np.all(ds.latent_p_know >= 0.0) and np.all(ds.latent_p_know <= 1.0)

    def test_knowledge_tree_is_acyclic_and_rooted(self) -> None:
        prereq = build_knowledge_tree(20)
        assert prereq[0] == []
        for kc, parents in prereq.items():
            for parent in parents:
                assert parent < kc  # 编号即拓扑序


class TestMasterySnapshot:
    @pytest.mark.parametrize(
        ("p_know", "level"),
        [(0.95, "熟练"), (0.80, "熟练"), (0.70, "基本掌握"), (0.50, "不稳定"), (0.10, "未掌握")],
    )
    def test_classify_thresholds(self, p_know: float, level: str) -> None:
        assert classify(p_know) == level

    def test_snapshot_is_sorted_by_knowledge_id(self) -> None:
        rows = snapshot({7: 0.5, 2: 0.9, 11: 0.1})
        assert [r.knowledge_id for r in rows] == [2, 7, 11]

    def test_snapshot_predicts_next_correctness(self) -> None:
        (row,) = snapshot({1: 0.3})
        assert row.next_p_correct == pytest.approx(0.3 * 0.9 + 0.7 * 0.2)

    def test_needs_practice_flag(self) -> None:
        rows = {r.knowledge_id: r for r in snapshot({1: 0.59, 2: 0.61})}
        assert rows[1].needs_practice and not rows[2].needs_practice

    def test_class_heat_averages_per_knowledge(self) -> None:
        per_student = {
            1: snapshot({5: 0.8}),
            2: snapshot({5: 0.4}),
        }
        assert class_heat(per_student, [5])[5] == pytest.approx(0.6)


PREREQ = {0: [], 1: [0], 2: [1], 3: [2], 4: []}


class TestRecommendation:
    def test_closure_collects_all_ancestors(self) -> None:
        assert prerequisite_closure(3, PREREQ) == {0, 1, 2}

    def test_closure_survives_a_cycle(self) -> None:
        cyclic = {0: [1], 1: [0]}
        assert prerequisite_closure(0, cyclic) == {1}

    def test_unlocked_requires_prerequisite_mastery(self) -> None:
        assert not is_unlocked(2, {0: 0.5, 1: 0.9}, PREREQ)
        assert is_unlocked(2, {0: 0.7, 1: 0.9}, PREREQ)

    def test_picks_weakest_unlocked_knowledge_first(self) -> None:
        snaps = [MasterySnapshot(0, 0.9, "熟练", 0.9), MasterySnapshot(1, 0.4, "不稳定", 0.5)]
        candidates = [
            CandidateItem(item_id=101, knowledge_id=0, difficulty=0.3),
            CandidateItem(item_id=201, knowledge_id=1, difficulty=0.3),
        ]
        assert recommend_next(snaps, candidates, PREREQ, top_k=1)[0].item_id == 201

    def test_locked_knowledge_is_excluded(self) -> None:
        snaps = [MasterySnapshot(0, 0.9, "熟练", 0.9), MasterySnapshot(1, 0.1, "未掌握", 0.2)]
        candidates = [
            CandidateItem(item_id=101, knowledge_id=0, difficulty=0.3),
            CandidateItem(item_id=301, knowledge_id=2, difficulty=0.1),
        ]
        picked = recommend_next(snaps, candidates, PREREQ, top_k=3)
        assert [c.item_id for c in picked] == [101]

    def test_same_mastery_prefers_easier_item(self) -> None:
        snaps = [MasterySnapshot(1, 0.4, "不稳定", 0.5), MasterySnapshot(0, 0.9, "熟练", 0.9)]
        candidates = [
            CandidateItem(item_id=1, knowledge_id=1, difficulty=0.8),
            CandidateItem(item_id=2, knowledge_id=1, difficulty=0.2),
        ]
        assert recommend_next(snaps, candidates, PREREQ, top_k=1)[0].item_id == 2

    def test_output_is_deterministic(self) -> None:
        snaps = snapshot({0: 0.9, 1: 0.3}, {0: BKTParams(), 1: BKTParams()})
        candidates = [CandidateItem(i, 1, 0.5) for i in range(5, 0, -1)]
        first = [c.item_id for c in recommend_next(snaps, candidates, PREREQ, top_k=5)]
        second = [c.item_id for c in recommend_next(snaps, candidates, PREREQ, top_k=5)]
        assert first == second == [1, 2, 3, 4, 5]
