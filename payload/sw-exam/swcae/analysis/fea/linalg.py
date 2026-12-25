"""对称正定方程组：变带宽（skyline）LDLᵀ 分解。一次分解，多个右端项。

算法：Bathe, Finite Element Procedures §8.2 的 active-column 思路（此处按行存下三角包络）。
代价 O(n·b²)，b 为半带宽；轴类模型 b=12，几百自由度在毫秒级。
"""
from __future__ import annotations

from collections.abc import Sequence

from swcae.core.errors import InputError, SingularSystemError

PIVOT_TOL = 1e-11           # 主元相对原对角元的下限：低于它视为机构/约束不足


class SkylineMatrix:
    """n×n 对称矩阵；只存每行从首个非零列到对角元。"""

    def __init__(self, n: int) -> None:
        if n < 1:
            raise InputError("矩阵阶数 ≥ 1")
        self.n = n
        self._first = list(range(n))
        self._rows: list[list[float]] = [[0.0] for _ in range(n)]

    def add(self, i: int, j: int, v: float) -> None:
        """累加 A[i][j]（调用方只需给下三角或上三角之一）。"""
        if j > i:
            i, j = j, i
        if j < self._first[i]:
            self._rows[i][:0] = [0.0] * (self._first[i] - j)
            self._first[i] = j
        self._rows[i][j - self._first[i]] += v

    def factor(self) -> LdlFactor:
        first, l_rows, d = self._first, [r[:] for r in self._rows], [0.0] * self.n
        for i in range(self.n):
            fi, row = first[i], l_rows[i]
            diag0 = row[-1]
            for j in range(fi, i):                      # row 暂存 g_ij = l_ij·d_j
                fj, rj = first[j], l_rows[j]
                k0 = max(fi, fj)
                row[j - fi] -= sum(a * b for a, b in zip(row[k0 - fi:j - fi], rj[k0 - fj:j - fj], strict=True))
            piv = diag0
            for j in range(fi, i):
                g = row[j - fi]
                row[j - fi] = g / d[j]
                piv -= g * row[j - fi]
            if not piv > PIVOT_TOL * abs(diag0) or diag0 <= 0:
                raise SingularSystemError(f"第 {i} 个自由度主元 {piv:.3g}（原对角 {diag0:.3g}）：约束不足或刚度为零")
            d[i] = piv
            row[-1] = 1.0
        return LdlFactor(first, l_rows, d)


class LdlFactor:
    def __init__(self, first: list[int], rows: list[list[float]], d: list[float]) -> None:
        self._first, self._rows, self._d = first, rows, d

    def solve(self, b: Sequence[float]) -> list[float]:
        n = len(self._d)
        if len(b) != n:
            raise InputError(f"右端项长度 {len(b)} ≠ {n}")
        x = list(b)
        for i in range(n):
            f = self._first[i]
            x[i] -= sum(a * y for a, y in zip(self._rows[i][:-1], x[f:i], strict=True))
        for i in range(n):
            x[i] /= self._d[i]
        for i in range(n - 1, -1, -1):
            f, xi = self._first[i], x[i]
            for k, a in enumerate(self._rows[i][:-1]):
                x[f + k] -= a * xi
        return x


def solve_dense(a: Sequence[Sequence[float]], b: Sequence[float]) -> list[float]:
    """小型对称正定稠密系统的便捷入口。"""
    m = SkylineMatrix(len(a))
    for i, row in enumerate(a):
        if len(row) != len(a):
            raise InputError("矩阵不是方阵")
        for j in range(i + 1):
            if abs(row[j] - a[j][i]) > 1e-9 * max(1.0, abs(row[j])):
                raise InputError("矩阵不对称")
            m.add(i, j, row[j])
    return m.factor().solve(b)
