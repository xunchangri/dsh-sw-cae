"""SOLIDWORKS 适配器：全包唯一碰 COM 的文件（comtypes / pywin32 延迟导入，Cage 里可正常 import 本模块）。

安全约束：只以 ReadOnly|Silent 打开调用方给的副本；不保存；只关自己打开的文档；不改 Visible、不结束进程。
主机上同时有用户的 SW 2024 与自动化用的 2026：连接后核对主版本号，不符即拒绝操作。

已知坑（DSH_PATCHES_AND_PROBES.md / EXAM_STATUS.md 实测）：
- comtypes 遇到 VT_ARRAY|VT_DISPATCH 返回值抛 NotImplementedError(8201) → 把同一对象桥接到 pywin32 再取；
- CreateTransform 只认 VT_ARRAY|VT_R8 → 传 array('d')，并读回 ArrayData 核对；
- 赋值 Transform2 可能静默无效 → 每次读回，不一致就解除固定重试，仍不一致则报错。
"""
from __future__ import annotations

import array
import ctypes
import importlib
import os
from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

from swcae.adapters.base import Capability, InterferenceRun, PartFacts
from swcae.adapters.sw_math import from_array16, to_array16
from swcae.analysis.interference import InterferenceFact
from swcae.core.errors import CaeError
from swcae.core.result import PortError, Status
from swcae.core.vec import RigidTransform, Vec3

SW_PART, SW_ASSEMBLY = 1, 2
OPEN_SILENT, OPEN_READ_ONLY = 1, 2
PROGID = "SldWorks.Application"
SIMULATION_PROGIDS = ("SldWorks.Simulation", "CosmosWorks.CosmosWorks")
POSE_TOL = 1e-6


class SolidWorksUnavailable(CaeError):
    """连不上 SOLIDWORKS、版本不符或文档打不开。errors 带原始证据。"""

    def __init__(self, message: str, errors: tuple[PortError, ...] = ()) -> None:
        super().__init__(message)
        self.errors = errors


def port_error(step: str, e: BaseException) -> PortError:
    """异常 → PortError；comtypes.COMError 与 pywintypes.com_error 都带 hresult。"""
    hr = getattr(e, "hresult", None)
    if hr is None and e.args and isinstance(e.args[0], int):
        hr = e.args[0]
    return PortError(step, type(e).__name__, str(e)[:300], hr if isinstance(hr, int) else None)


def _has(obj: Any, name: str) -> bool:
    """hasattr 的安全版：comtypes 动态对象对未知名字抛 COMError 而不是 AttributeError，hasattr 会把它漏出来。"""
    try:
        getattr(obj, name)
    except Exception:
        return False
    return True


def _is_late(obj: Any) -> bool:
    """是否 pywin32 对象。只看实例字典：SW 类型库里带 IUnknown 方法，pywin32 对象上也能取到 QueryInterface，
    拿它判断会把 pywin32 对象当成 comtypes 指针（真机现象：TypeError ... can not be converted to a COM object）。"""
    return "_oleobj_" in getattr(obj, "__dict__", {})


def _is_object(v: Any) -> bool:
    return _is_late(v) or _has(v, "QueryInterface")


def _get(obj: Any, name: str, *args: Any) -> Any:
    """统一属性/方法访问：同名成员在 comtypes 与 pywin32 里可能一个是方法一个是属性。"""
    v = getattr(obj, name)
    if args:
        return v(*args)
    return v if _is_object(v) or not callable(v) else v()


def _first_object(ret: Any) -> Any:
    if isinstance(ret, (list, tuple)):
        return next((x for x in ret if x is not None and not isinstance(x, (int, float, str))), None)
    return ret


class SolidWorksSession:
    """一个连接 + 至多一个打开的装配。实现 Interference/Collision/Motion/Simulation 端口与 FactSource。"""

    def __init__(self, expected_major: int | None = 34, log: Callable[[str], None] = print) -> None:
        self._log = log
        self._errors: list[PortError] = []
        try:
            client = importlib.import_module("comtypes.client")
            self._app: Any = client.CreateObject(PROGID)
            self._gen: Any = importlib.import_module("comtypes.gen.SldWorks")
            self.revision = str(_get(self._app, "RevisionNumber"))
        except Exception as e:
            raise SolidWorksUnavailable("无法连接 SOLIDWORKS", (port_error("connect", e),)) from e
        major = self.revision.split(".")[0]
        if expected_major is not None and major != str(expected_major):
            raise SolidWorksUnavailable(f"连到的是版本 {self.revision}，期望主版本 {expected_major}；未做任何操作")
        self._md: Any = None
        self._asm: Any = None
        self._title = ""
        self._comps: dict[str, Any] = {}

    # ---------------- 底层工具 ----------------
    def _qi(self, obj: Any, iface: str) -> Any:
        return obj.QueryInterface(getattr(self._gen, iface))

    @staticmethod
    def _late(obj: Any) -> Any:
        """comtypes 指针 → 指向同一 COM 对象的 pywin32 动态对象。"""
        if _is_late(obj):
            return obj
        pythoncom = importlib.import_module("pythoncom")
        wc = importlib.import_module("win32com.client")
        idispatch = importlib.import_module("comtypes.automation").IDispatch
        addr = ctypes.cast(obj.QueryInterface(idispatch), ctypes.c_void_p).value
        return wc.Dispatch(pythoncom.ObjectFromAddress(addr, pythoncom.IID_IDispatch))

    def _objects(self, owner: Any, name: str, *args: Any) -> list[Any]:
        """取对象数组：comtypes 直取 → 失败（8201）再经 pywin32 桥。两条都失败抛后者。"""
        try:
            ret = _get(owner, name, *args)
        except Exception as first:
            self._log(f"  [array] {name}: {type(first).__name__} -> pywin32 bridge")
            ret = _get(self._late(owner), name, *args)
        if ret is None:
            return []
        return list(ret) if isinstance(ret, (list, tuple)) else [ret]

    def _try(self, step: str, fn: Callable[[], Any], errors: list[PortError]) -> Any:
        try:
            return fn()
        except Exception as e:
            errors.append(port_error(step, e))
            return None

    # ---------------- 文档 ----------------
    def _open(self, path: str, kind: int) -> Any:
        try:
            ret = self._app.OpenDoc6(path, kind, OPEN_SILENT | OPEN_READ_ONLY, "", 0, 0)
        except Exception as e:
            raise SolidWorksUnavailable(f"OpenDoc6 失败 {path}", (port_error("OpenDoc6", e),)) from e
        raw = _first_object(ret)
        if raw is None:
            raise SolidWorksUnavailable(f"OpenDoc6 没有返回文档 {path}：{ret!r}"[:300])
        return self._qi(raw, "IModelDoc2")

    def open_assembly(self, path: str) -> None:
        self.close()
        self._md = self._open(path, SW_ASSEMBLY)
        self._title = str(_get(self._md, "GetTitle"))
        self._asm = self._qi(self._md, "IAssemblyDoc")
        self._log(f"  [open] {self._title} (SW {self.revision})")

    def close(self) -> None:
        """只关自己打开的那一个文档。"""
        if self._md is None:
            return
        self._comps, self._asm, self._md = {}, None, None
        self._try("CloseDoc", lambda: self._app.CloseDoc(self._title), self._errors)

    def _require_assembly(self) -> None:
        if self._asm is None:
            raise SolidWorksUnavailable("尚未 open_assembly()")

    # ---------------- 组件与位姿 ----------------
    def _components(self) -> dict[str, Any]:
        """组件名 → comtypes IComponent2。先拿名字，再用 GetComponentByName 取早绑定指针。"""
        self._require_assembly()
        if not self._comps:
            for c in self._objects(self._asm, "GetComponents", True):
                name = str(_get(c, "Name2"))
                early = self._asm.GetComponentByName(name)
                self._comps[name] = self._qi(early if early is not None else c, "IComponent2")
        return self._comps

    def component_paths(self) -> dict[str, str]:
        """组件名 → 实际加载的零件文件，用来证明没有加载到副本目录之外的原件。"""
        return {k: str(_get(c, "GetPathName")) for k, c in self._components().items()}

    def _pose(self, comp: Any) -> RigidTransform:
        xf = self._qi(comp.Transform2, "IMathTransform")
        return from_array16([float(v) for v in xf.ArrayData])

    def poses(self) -> tuple[dict[str, RigidTransform], tuple[PortError, ...]]:
        errors: list[PortError] = []
        comps = self._try("GetComponents", self._components, errors) or {}
        out: dict[str, RigidTransform] = {}
        for name, c in comps.items():
            pose = self._try(f"Transform2 get {name}", partial(self._pose, c), errors)
            if pose is not None:
                out[name] = pose
        return out, tuple(errors)

    def _math_transform(self, pose: RigidTransform) -> Any:
        want = to_array16(pose)
        mu = self._qi(_get(self._app, "GetMathUtility"), "IMathUtility")
        xf = self._qi(mu.CreateTransform(array.array("d", want)), "IMathTransform")
        got = list(xf.ArrayData)
        if max(abs(got[i] - want[i]) for i in range(13)) > 1e-12:
            raise CaeError(f"CreateTransform 读回不一致 {got[:12]}")
        return xf

    def _unfix(self, comp: Any) -> None:
        self._md.ClearSelection2(True)
        comp.Select4(False, None, False)
        self._asm.UnfixComponent()
        self._md.ClearSelection2(True)

    def _place_one(self, comp: Any, pose: RigidTransform) -> None:
        xf = self._math_transform(pose)

        def put() -> None:
            comp.Transform2 = xf

        def unfix_put() -> None:
            self._unfix(comp)
            comp.Transform2 = xf

        tried: list[str] = []
        for label, fn in (("put", put), ("unfix+put", unfix_put),
                          ("solve", lambda: comp.SetTransformAndSolve2(xf))):
            try:
                fn()
                dr, dt = pose.max_abs_diff(self._pose(comp))
            except Exception as e:
                tried.append(f"{label}: {type(e).__name__} {str(e)[:80]}")
                continue
            if dr <= POSE_TOL and dt <= POSE_TOL:
                return
            tried.append(f"{label}: 读回差 rot={dr:.3g} t={dt:.3g}mm")
        raise CaeError("Transform2 未生效：" + " | ".join(tried))

    def place(self, poses: Mapping[str, RigidTransform]) -> tuple[PortError, ...]:
        errors: list[PortError] = []
        comps = self._try("GetComponents", self._components, errors) or {}
        for name, pose in poses.items():
            if name not in comps:
                errors.append(PortError("place", "KeyError", f"没有组件 {name}"))
                continue
            self._try(f"Transform2 put {name}", partial(self._place_one, comps[name], pose), errors)
        self._try("EditRebuild3", lambda: self._md.EditRebuild3(), errors)
        return tuple(errors)

    # ---------------- 干涉 ----------------
    def interferences(self) -> InterferenceRun:
        errors: list[PortError] = []
        try:
            self._require_assembly()
            mgr = self._qi(_get(self._asm, "InterferenceDetectionManager"), "IInterferenceDetectionMgr")
        except Exception as e:
            return InterferenceRun(Status.UNAVAILABLE, errors=(port_error("InterferenceDetectionManager", e),))
        for name, value in (("TreatCoincidenceAsInterference", False), ("TreatSubAssembliesAsComponents", False),
                            ("IncludeMultibodyPartInterferences", False), ("ShowIgnoredInterferences", False),
                            ("MakeInterferingPartsTransparent", False)):
            self._try(f"set {name}", partial(setattr, mgr, name, value), errors)
        try:
            items = self._objects(mgr, "GetInterferences")
            count = self._try("GetInterferenceCount", lambda: int(_get(mgr, "GetInterferenceCount")), errors)
            facts = tuple(self._fact(k, it, errors) for k, it in enumerate(items))
        except Exception as e:
            errors.append(port_error("GetInterferences", e))
            return InterferenceRun(Status.UNAVAILABLE, errors=tuple(errors))
        finally:
            self._try("Done", lambda: mgr.Done(), errors)
        if count is not None and count != len(facts):
            errors.append(PortError("GetInterferences", "CountMismatch", f"count={count} items={len(facts)}"))
        return InterferenceRun(Status.PARTIAL if errors else Status.OK, facts, tuple(errors), count)

    def _names(self, item: Any, member: str) -> tuple[str, ...]:
        return tuple(str(_get(c, "Name2")) for c in self._objects(item, member))

    def _fact(self, k: int, item: Any, errors: list[PortError]) -> InterferenceFact:
        names: tuple[str, ...] = ()
        failed: list[PortError] = []
        for member in ("Components", "GetComponents"):
            got = self._try(f"#{k} {member}", partial(self._names, item, member), failed)
            if got:
                names = got
                break
        if not names:
            errors += failed or [PortError(f"#{k}", "NoComponents", "组件列表为空")]
        vol = self._try(f"#{k} Volume", lambda: float(_get(item, "Volume")) * 1e9, errors)
        fast = self._try(f"#{k} IsFastener", lambda: bool(_get(item, "IsFastener")), errors)
        poss = self._try(f"#{k} IsPossibleInterference", lambda: bool(_get(item, "IsPossibleInterference")), errors)
        return InterferenceFact(names or (f"?#{k}",), vol, is_fastener=fast, is_possible=poss, box=self._region(k, item))

    def _region(self, k: int, item: Any) -> tuple[Vec3, Vec3] | None:
        """重叠体的包围盒。只是定位用的附加信息：取不到时记日志并返回 None，不影响检测状态。"""
        try:
            body = _get(item, "GetInterferenceBody")
            if not _is_late(body):                          # 经桥拿到的 pywin32 对象可直接用
                body = self._qi(body, "IBody2")
            b = [float(v) * 1000 for v in _get(body, "GetBodyBox")]
            return (b[0], b[1], b[2]), (b[3], b[4], b[5])
        except Exception as e:
            if k == 0:
                self._log(f"  [region] GetInterferenceBody/GetBodyBox: {type(e).__name__} {str(e)[:120]}")
            return None

    def collisions(self) -> InterferenceRun:
        """逐帧判碰目前复用干涉检测：慢，但体积可与基线相减。ICollisionDetectionManager 的签名待探针确认后再接入。"""
        return self.interferences()

    # ---------------- 零件事实 ----------------
    def part_facts(self, path: str) -> PartFacts:
        name, errors = os.path.basename(path), list[PortError]()
        try:
            md = self._open(path, SW_PART)
        except SolidWorksUnavailable as e:
            return PartFacts(name, None, None, None, e.errors or (port_error("open", e),))
        try:
            mp = self._try("CreateMassProperty",
                           lambda: self._qi(md.Extension.CreateMassProperty(), "IMassProperty"), errors)
            vol = None if mp is None else self._try("Volume", lambda: float(_get(mp, "Volume")) * 1e9, errors)
            raw = self._try("GetPartBox", lambda: [float(v) * 1000 for v in self._qi(md, "IPartDoc").GetPartBox(True)],
                            errors)
            lo: Vec3 | None = (raw[0], raw[1], raw[2]) if raw else None
            hi: Vec3 | None = (raw[3], raw[4], raw[5]) if raw else None
            return PartFacts(name, vol, lo, hi, tuple(errors))
        finally:
            self._try("CloseDoc", lambda: self._app.CloseDoc(str(_get(md, "GetTitle"))), self._errors)

    # ---------------- 能力探测 ----------------
    def simulation(self) -> Capability:
        """只查询已加载的 Simulation 插件，不主动加载（无许可时加载会弹模态框）。"""
        notes: list[str] = []
        for progid in SIMULATION_PROGIDS:
            try:
                obj = self._app.GetAddInObject(progid)
            except Exception as e:
                notes.append(f"{progid}: {type(e).__name__} {str(e)[:80]}")
                continue
            if obj is not None:
                return Capability("FEA", "SOLIDWORKS Simulation", Status.OK, progid)
            notes.append(f"{progid}: None（插件未加载或无许可）")
        return Capability("FEA", "SOLIDWORKS Simulation", Status.UNAVAILABLE, " | ".join(notes))

    def motion_study(self) -> Capability:
        try:
            self._require_assembly()
            mgr = self._late(_get(self._md.Extension, "GetMotionStudyManager"))
            count = _get(mgr, "GetMotionStudyCount")
            return Capability("MOTION", "MotionStudyManager", Status.OK, f"study count={count}")
        except Exception as e:
            err = port_error("GetMotionStudyManager", e)
            return Capability("MOTION", "MotionStudyManager", Status.UNAVAILABLE, f"{err.type}: {err.message}")

    def collision_manager(self) -> Capability:
        """只确认对象能拿到并能 SetAssembly，不做检测。"""
        try:
            self._require_assembly()
            mgr = self._qi(_get(self._app, "GetCollisionDetectionManager"), "ICollisionDetectionManager")
            r = mgr.SetAssembly(self._asm)
            return Capability("MOTION", "CollisionDetectionManager", Status.OK, f"SetAssembly -> {r!r}"[:200])
        except Exception as e:
            err = port_error("GetCollisionDetectionManager", e)
            return Capability("MOTION", "CollisionDetectionManager", Status.UNAVAILABLE, f"{err.type}: {err.message}")

    def signatures(self, interfaces: tuple[str, ...]) -> dict[str, list[str]]:
        """从 comtypes 生成模块里读接口的方法签名（名字 + 参数标志），给写适配器的人看。"""
        out: dict[str, list[str]] = {}
        for name in interfaces:
            cls = getattr(self._gen, name, None)
            if cls is None:
                out[name] = ["<not in typelib>"]
                continue
            specs = list(getattr(cls, "_methods_", [])) + list(getattr(cls, "_disp_methods_", []))
            out[name] = [f"{getattr(s, 'name', s)} {getattr(s, 'paramflags', '')}"[:300] for s in specs]
        return out

    def screenshot(self, path: str, width: int = 1600, height: int = 1000) -> tuple[PortError, ...]:
        errors: list[PortError] = []
        ok = self._try("SaveBMP", lambda: self._md.SaveBMP(path, width, height), errors)
        if not errors and not ok:
            errors.append(PortError("SaveBMP", "ReturnedFalse", path))
        return tuple(errors)
