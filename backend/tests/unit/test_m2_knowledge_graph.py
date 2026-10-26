"""知识点前驱图的确定性纯函数测试。"""

from __future__ import annotations

from ktrack.engine.knowledge_graph import (
    find_prerequisite_cycle_path,
    prerequisite_closure,
)


def test_prerequisite_closure_includes_direct_and_indirect_ancestors() -> None:
    graph = {1: [], 2: [1], 3: [2], 4: [2, 3]}

    assert prerequisite_closure(4, graph) == {1, 2, 3}


def test_prerequisite_closure_handles_deep_graph_iteratively() -> None:
    graph = {node: [node - 1] for node in range(1, 1501)}
    graph[0] = []

    assert len(prerequisite_closure(1500, graph)) == 1500


def test_prerequisite_closure_excludes_start_and_terminates_on_existing_cycle() -> None:
    graph = {1: [2], 2: [1]}

    assert prerequisite_closure(1, graph) == {2}


def test_cycle_path_reports_self_loop() -> None:
    assert find_prerequisite_cycle_path(7, 7, {}) == (7, 7)


def test_cycle_path_reports_indirect_loop() -> None:
    graph = {1: [], 2: [1], 3: [2]}

    assert find_prerequisite_cycle_path(1, 3, graph) == (1, 3, 2, 1)


def test_cycle_path_returns_none_for_acyclic_addition() -> None:
    graph = {1: [], 2: [1], 3: []}

    assert find_prerequisite_cycle_path(3, 2, graph) is None


def test_cycle_path_is_deterministic_for_multiple_paths() -> None:
    graph = {1: [], 2: [1], 3: [1], 4: [3, 2]}

    assert find_prerequisite_cycle_path(1, 4, graph) == (1, 4, 2, 1)
