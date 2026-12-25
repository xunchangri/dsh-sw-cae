"""粗筛：沿 X 的 sweep-and-prune（排序 + 活动表），再比较 Y/Z。最坏 O(n²)，典型接近 O(n log n + k)。"""
from __future__ import annotations

from collections.abc import Sequence

from swcae.core.mesh import Aabb


def cross_pairs(a: Sequence[Aabb], b: Sequence[Aabb], gap: float = 0.0) -> list[tuple[int, int]]:
    """两组盒子之间间隙 ≤ gap 的 (i, j) 对。"""
    events = sorted([(box.lo[0] - gap, 0, i) for i, box in enumerate(a)]
                    + [(box.lo[0], 1, j) for j, box in enumerate(b)])
    active: tuple[list[int], list[int]] = ([], [])
    groups = (a, b)
    out: list[tuple[int, int]] = []
    for _, g, k in events:
        box = groups[g][k]
        other = 1 - g
        keep = [m for m in active[other] if groups[other][m].hi[0] + gap >= box.lo[0]]
        active[other][:] = keep
        for m in keep:
            if box.overlaps(groups[other][m], gap):
                out.append((k, m) if g == 0 else (m, k))
        active[g].append(k)
    return sorted(out)


def self_pairs(boxes: Sequence[Aabb], gap: float = 0.0) -> list[tuple[int, int]]:
    """一组盒子内部间隙 ≤ gap 的 (i, j) 对，i < j。"""
    order = sorted(range(len(boxes)), key=lambda i: boxes[i].lo[0])
    active: list[int] = []
    out: list[tuple[int, int]] = []
    for i in order:
        active = [j for j in active if boxes[j].hi[0] + gap >= boxes[i].lo[0]]
        out += [(min(i, j), max(i, j)) for j in active if boxes[i].overlaps(boxes[j], gap)]
        active.append(i)
    return sorted(out)
