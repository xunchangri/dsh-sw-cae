"""跨层交换的结果数据类。全部可 `to_dict()` 成 JSON 基本类型；出现 NaN/Inf 直接报错而不是写进报告。"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum

from swcae.core.errors import InputError
from swcae.core.units import finite, positive
from swcae.core.vec import Vec3

Json = None | bool | int | float | str | list["Json"] | dict[str, "Json"]


def jsonable(v: object) -> Json:
    """dataclass / Enum / 容器 → JSON 基本类型。"""
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        if not math.isfinite(v):
            raise InputError("结果中出现 NaN/Inf")
        return v
    if isinstance(v, Enum):
        return jsonable(v.value)
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        return {f.name: jsonable(getattr(v, f.name)) for f in dataclasses.fields(v)}
    if isinstance(v, Mapping):
        return {str(jsonable(k)): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set, frozenset)):
        items = sorted(v, key=str) if isinstance(v, (set, frozenset)) else v
        return [jsonable(x) for x in items]
    raise InputError(f"不能序列化 {type(v).__name__}")


class Record:
    """给 dataclass 混入 to_dict()。"""

    def to_dict(self) -> dict[str, Json]:
        d = jsonable(self)
        if not isinstance(d, dict):
            raise InputError(f"{type(self).__name__} 不是 dataclass")
        return d


class Level(Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


@dataclass(frozen=True)
class Diagnostic(Record):
    level: Level
    code: str
    message: str


class Status(Enum):
    """一次外部采集/计算的完整度。"""

    OK = "ok"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class PortError(Record):
    """外部调用失败的原始证据。"""

    step: str
    type: str
    message: str
    hresult: int | None = None


# ---------------- 干涉 ----------------

class FindingKind(Enum):
    REAL = "real"                     # 真实体积干涉
    CONTACT = "contact"               # 贴合/公差配合：无实质体积
    EXPECTED = "expected"             # 正确的模型里也会重叠（螺纹按大径光杆/小径光孔画），规则豁免
    PLACEHOLDER = "placeholder"       # 其中一件只是占位体（如用圆管代替弹簧），重叠不反映真实形状
    UNKNOWN = "unknown"               # 缺体积等关键事实，不能下结论


@dataclass(frozen=True)
class Finding(Record):
    components: tuple[str, ...]
    kind: FindingKind
    volume_mm3: float | None
    depth_mm: float | None = None
    points: tuple[Vec3, ...] = ()
    reason: str = ""
    box: tuple[Vec3, Vec3] | None = None      # 重叠区包围盒（装配坐标，mm）


# ---------------- 运动 ----------------

@dataclass(frozen=True)
class Frame(Record):
    """一个时间步：各旋转件的转角（deg，绕其正轴右手定则）与主轴轴向位移（mm，正轴向）。"""

    index: int
    t_s: float
    angles_deg: Mapping[str, float]
    axial_mm: float


# ---------------- 有限元 ----------------

@dataclass(frozen=True)
class SolveResult(Record):
    """一个工况的有限元汇总。位移 mm、转角 rad、应力 MPa、力 N、力矩 N·mm。"""

    case: str
    max_deflection_mm: float
    max_deflection_at_mm: float
    max_twist_rad: float
    max_von_mises_mpa: float
    max_von_mises_at_mm: float
    safety_factor: float | None
    equilibrium_residual: float
    diagnostics: tuple[Diagnostic, ...] = ()


# ---------------- 强度校核 ----------------

class Verdict(Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    NEED_MORE_DATA = "NEED_MORE_DATA"
    ERROR = "ERROR"
    INFO = "INFO"                     # 只给数值，不参与判定


class Limit(Enum):
    AT_MOST = "<="                    # 值不得超过许用
    AT_LEAST = ">="                   # 值不得低于下限（安全系数类）


@dataclass(frozen=True)
class CheckResult(Record):
    """一条校核。ratio 为利用率：≤1 合格（AT_LEAST 时取 下限/值）。"""

    item: str
    formula: str
    inputs: Mapping[str, float | str]
    value: float | None
    unit: str
    allowable: float | None
    ratio: float | None
    verdict: Verdict
    limit: Limit = Limit.AT_MOST
    assumptions: tuple[str, ...] = field(default=())
    source: str = ""


def check(item: str, formula: str, inputs: Mapping[str, float | str], value: float, unit: str,
          allowable: float | None, *, limit: Limit = Limit.AT_MOST, assumptions: tuple[str, ...] = (),
          source: str = "") -> CheckResult:
    """由数值和许用值得出判定；许用值缺失 → NEED_MORE_DATA。"""
    finite(value, item)
    if allowable is None:
        return CheckResult(item, formula, inputs, value, unit, None, None, Verdict.NEED_MORE_DATA, limit,
                           assumptions, source)
    positive(allowable, f"{item} 许用值")
    ratio = allowable / positive(value, item) if limit is Limit.AT_LEAST else value / allowable
    return CheckResult(item, formula, inputs, value, unit, allowable, ratio,
                       Verdict.PASS if ratio <= 1.0 else Verdict.FAIL, limit, assumptions, source)


def info(item: str, formula: str, inputs: Mapping[str, float | str], value: float, unit: str, *,
         assumptions: tuple[str, ...] = (), source: str = "") -> CheckResult:
    """只报数值、不判定。"""
    return CheckResult(item, formula, inputs, finite(value, item), unit, None, None, Verdict.INFO,
                       assumptions=assumptions, source=source)


def failed_check(item: str, error: Exception) -> CheckResult:
    """输入非法时把异常变成 ERROR 级结果，让批量报告能继续。"""
    return CheckResult(item, "", {}, None, "", None, None, Verdict.ERROR,
                       assumptions=(f"{type(error).__name__}: {error}",))
