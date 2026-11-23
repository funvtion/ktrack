"""知识点前驱图的确定性纯函数测试。"""

from __future__ import annotations

from ktrack.engine.knowledge_graph import (
    descendant_closure,
    find_batch_prerequisite_cycle,
    find_prerequisite_cycle_path,
    prerequisite_closure,
    would_create_parent_cycle,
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


def test_descendant_closure_includes_root_and_all_levels() -> None:
    children = {1: [2, 3], 2: [4], 3: [], 4: [5]}

    assert descendant_closure(1, children) == {1, 2, 3, 4, 5}


def test_descendant_closure_handles_unknown_leaf() -> None:
    assert descendant_closure(99, {}) == {99}


def test_descendant_closure_terminates_on_repeated_nodes_and_cycles() -> None:
    children = {1: [2, 3], 2: [3], 3: [1]}

    assert descendant_closure(1, children) == {1, 2, 3}


def test_descendant_closure_handles_deep_trees_iteratively() -> None:
    children = {node: [node + 1] for node in range(1500)}

    assert len(descendant_closure(0, children)) == 1501


def test_parent_change_rejects_self_or_descendant_and_allows_other_nodes() -> None:
    children = {1: [2], 2: [3], 4: []}
    assert would_create_parent_cycle(1, 1, children)
    assert would_create_parent_cycle(1, 3, children)
    assert not would_create_parent_cycle(1, 4, children)
    assert not would_create_parent_cycle(1, None, children)
    assert not would_create_parent_cycle(3, 1, children)
    assert children == {1: [2], 2: [3], 4: []}


def test_parent_cycle_detection_terminates_with_existing_cycle() -> None:
    assert would_create_parent_cycle(1, 2, {1: [2], 2: [1]})
    assert not would_create_parent_cycle(1, 3, {1: [2], 2: [1]})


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


def test_batch_cycle_detects_cycle_formed_by_multiple_new_edges() -> None:
    graph = {1: [], 2: [], 3: []}
    result = find_batch_prerequisite_cycle([(1, 2), (2, 3), (3, 1)], graph)
    assert result == (2, (3, 1, 2, 3))
    assert graph == {1: [], 2: [], 3: []}


def test_batch_cycle_handles_existing_edges_self_loop_and_acyclic_input() -> None:
    graph = {2: [1]}
    assert find_batch_prerequisite_cycle([(3, 2), (1, 3)], graph) == (1, (1, 3, 2, 1))
    assert find_batch_prerequisite_cycle([(3, 3)], graph) == (0, (3, 3))
    assert find_batch_prerequisite_cycle([(3, 2)], graph) is None
    assert find_batch_prerequisite_cycle([], graph) is None
    assert graph == {2: [1]}
