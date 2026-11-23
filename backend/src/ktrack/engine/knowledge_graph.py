"""纯函数知识点前驱图工具。"""

from __future__ import annotations

from collections.abc import Hashable, Mapping, Sequence
from typing import TypeVar

Node = TypeVar("Node", bound=Hashable)


def prerequisite_closure(
    knowledge_id: Node,
    direct_prerequisites: Mapping[Node, Sequence[Node]],
) -> set[Node]:
    """返回知识点的全部直接与间接前驱。

    使用迭代遍历，避免深层图触发 Python 递归深度限制。结果不包含起点；
    对已有环采取 visited 去重，避免循环，但新增边应先用
    :func:`find_prerequisite_cycle_path` 校验。
    """
    found: set[Node] = set()
    pending = list(direct_prerequisites.get(knowledge_id, ()))
    while pending:
        prerequisite = pending.pop()
        if prerequisite == knowledge_id or prerequisite in found:
            continue
        found.add(prerequisite)
        pending.extend(direct_prerequisites.get(prerequisite, ()))
    return found


def descendant_closure(
    knowledge_id: Node,
    direct_children: Mapping[Node, Sequence[Node]],
) -> set[Node]:
    """返回知识点自身及其全部层级后代。

    ``direct_children`` 表示知识点树中的直接子节点，不是前驱边。结果包含
    ``knowledge_id``，对输入中已有环使用 visited 去重并终止。结果是集合；
    面向用户展示时应由调用层按 ``sort_order, code, id`` 排序。
    """
    found: set[Node] = {knowledge_id}
    pending = list(direct_children.get(knowledge_id, ()))
    while pending:
        child = pending.pop()
        if child in found:
            continue
        found.add(child)
        pending.extend(direct_children.get(child, ()))
    return found


def would_create_parent_cycle(
    knowledge_id: Node,
    new_parent_id: Node | None,
    direct_children: Mapping[Node, Sequence[Node]],
) -> bool:
    """判断为节点设置新父节点是否会形成树环。

    将父节点设为自身或当前后代会成环；设为 None 表示移动到根。调用方
    负责节点存在性、同课程、授权和并发控制；输入只含树边，不含前驱边。
    """
    if new_parent_id is None:
        return False
    return new_parent_id in descendant_closure(knowledge_id, direct_children)


def find_prerequisite_cycle_path(
    knowledge_id: Node,
    new_prerequisite_id: Node,
    direct_prerequisites: Mapping[Node, Sequence[Node]],
) -> tuple[Node, ...] | None:
    """返回新增前驱边会形成的环路径；无环时返回 ``None``。

    邻接表约定为 ``知识点 -> 它的直接前驱列表``。例如已有 ``B -> A``，
    再添加 ``A -> B`` 时返回 ``(A, B, A)``。路径搜索按节点字符串排序邻居，
    使相同图输入得到确定结果。
    """
    if knowledge_id == new_prerequisite_id:
        return (knowledge_id, knowledge_id)

    parent_by_node: dict[Node, Node | None] = {new_prerequisite_id: None}
    pending = [new_prerequisite_id]
    while pending:
        current = pending.pop()
        if current == knowledge_id:
            reverse_path: list[Node] = [current]
            while parent_by_node[reverse_path[-1]] is not None:
                parent = parent_by_node[reverse_path[-1]]
                assert parent is not None
                reverse_path.append(parent)
            path = list(reversed(reverse_path))
            return (knowledge_id, *path)

        neighbors = sorted(direct_prerequisites.get(current, ()), key=str, reverse=True)
        for neighbor in neighbors:
            if neighbor not in parent_by_node:
                parent_by_node[neighbor] = current
                pending.append(neighbor)
    return None


def find_batch_prerequisite_cycle(
    edges: Sequence[tuple[Node, Node]],
    direct_prerequisites: Mapping[Node, Sequence[Node]],
) -> tuple[int, tuple[Node, ...]] | None:
    """按输入顺序检查拟新增边，返回首条成环边的索引和闭合路径。

    在私有图副本上逐条添加已检查的边，不修改输入。节点存在性、重复边、
    课程权限及事务控制由调用方负责，索引仅供内部定位，不定义 API 字段。
    """
    graph = {node: list(prerequisites) for node, prerequisites in direct_prerequisites.items()}
    for index, (knowledge_id, prerequisite_id) in enumerate(edges):
        cycle = find_prerequisite_cycle_path(knowledge_id, prerequisite_id, graph)
        if cycle is not None:
            return index, cycle
        graph.setdefault(knowledge_id, []).append(prerequisite_id)
    return None
