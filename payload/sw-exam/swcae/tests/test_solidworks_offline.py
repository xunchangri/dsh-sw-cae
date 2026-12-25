"""用假 COM 对象驱动真适配器：复现真机已知坑（8201 数组、list 编码错误、Transform2 静默无效、版本不符）。

只能证明适配器在“我们理解的 COM 行为”下正确；真实接口行为以 host/run_cae_probe.py 的输出为准。
"""
from __future__ import annotations

import array
import subprocess
import sys
import tempfile
import types
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from swcae.adapters.solidworks import SolidWorksSession, SolidWorksUnavailable, _get, port_error
from swcae.adapters.sw_math import from_array16, to_array16
from swcae.adapters.workspace import copy_assembly
from swcae.analysis.replay import replay
from swcae.cases.runs import replay_timeline
from swcae.cases.threading_table import ThreadingTable
from swcae.core.errors import InputError
from swcae.core.result import Status
from swcae.core.vec import EZ, RigidTransform, norm, sub


class Com:
    def QueryInterface(self, iface: object) -> Com:
        return self


class ComError(Exception):
    def __init__(self, hresult: int, text: str) -> None:
        super().__init__(hresult, text)
        self.hresult = hresult


class Xform(Com):
    def __init__(self, data: Sequence[float]) -> None:
        self.ArrayData = tuple(data)


class MathUtility(Com):
    def CreateTransform(self, data: object) -> Xform:
        return Xform(data if isinstance(data, array.array) else [0.0] * 16)      # list 会被 SW 解成乱数据


class Component(Com):
    def __init__(self, name: str, pose: RigidTransform, fixed: bool = True, dead: bool = False) -> None:
        self.Name2, self.fixed, self.dead = name, fixed, dead
        self._xf = Xform(to_array16(pose))

    @property
    def Transform2(self) -> Xform:
        return self._xf

    @Transform2.setter
    def Transform2(self, xf: Xform) -> None:
        if not self.fixed and not self.dead:
            self._xf = xf                                                          # 固定件：静默不动

    def SetTransformAndSolve2(self, xf: Xform) -> None:
        self.Transform2 = xf

    def Select4(self, append: bool, data: object, popup: bool) -> bool:
        Assembly.selected = self
        return True

    def GetPathName(self) -> str:
        return f"C:\\tmp\\parts\\{self.Name2}.SLDPRT"


class Body(Com):
    def GetBodyBox(self) -> tuple[float, ...]:
        return (0.001, 0.002, 0.003, 0.004, 0.005, 0.006)


class LateBody(Body):
    """真机上经桥拿到的 IBody2：pywin32 对象，但类型库让它也有 QueryInterface，一调用就抛 TypeError。"""

    def __init__(self) -> None:
        self._oleobj_ = object()

    def QueryInterface(self, iface: object) -> Com:
        raise TypeError("The Python instance can not be converted to a COM object")


class Interference(Com):
    IsPossibleInterference = False
    body: Body | None = None

    def GetInterferenceBody(self) -> Body:
        if self.body is None:
            raise ComError(-2147467259, "未指定的错误")
        return self.body

    def __init__(self, comps: Sequence[Component], volume_m3: float, fastener: bool) -> None:
        self._comps, self.Volume, self.IsFastener = tuple(comps), volume_m3, fastener

    @property
    def Components(self) -> tuple[Component, ...]:
        return self._comps


class Manager(Com):
    def __init__(self, items: Sequence[Interference], count: int | None = None, broken: bool = False) -> None:
        self.items, self.count, self.broken, self.done = tuple(items), count, broken, 0
        self.late = False

    def GetInterferences(self) -> tuple[Interference, ...]:
        if self.broken:
            raise ComError(-2147417851, "服务器出现意外情况")
        if not self.late:
            raise NotImplementedError("typecode 8201 = 0x2009)")
        return self.items

    def GetInterferenceCount(self) -> int:
        return len(self.items) if self.count is None else self.count

    def Done(self) -> None:
        self.done += 1


class Assembly(Com):
    selected: Component | None = None

    def __init__(self, comps: Sequence[Component], manager: Manager) -> None:
        self.comps, self.InterferenceDetectionManager, self.late = comps, manager, False

    def GetTitle(self) -> str:
        return "ZP_cae.SLDASM"

    def GetComponents(self, top: bool) -> tuple[Component, ...]:
        if not self.late:
            raise NotImplementedError("typecode 8201 = 0x2009)")
        return tuple(self.comps)

    def GetComponentByName(self, name: str) -> Component | None:
        return next((c for c in self.comps if c.Name2 == name), None)

    def ClearSelection2(self, all_: bool) -> None:
        Assembly.selected = None

    def UnfixComponent(self) -> None:
        if Assembly.selected is not None:
            Assembly.selected.fixed = False

    def EditRebuild3(self) -> bool:
        return True


class App(Com):
    def __init__(self, doc: Assembly | None, revision: str = "34.3.2") -> None:
        self.doc, self.revision, self.closed, self.opened = doc, revision, list[str](), list[tuple[Any, ...]]()

    def RevisionNumber(self) -> str:
        return self.revision

    def GetMathUtility(self) -> MathUtility:
        return MathUtility()

    def OpenDoc6(self, *args: Any) -> list[Any]:
        self.opened.append(args)
        return [0, 128, self.doc]

    def CloseDoc(self, title: str) -> None:
        self.closed.append(title)

    def GetAddInObject(self, progid: str) -> None:
        return None


def late(obj: Any) -> Any:
    obj.late = True
    return obj


def session(app: App | Exception) -> SolidWorksSession:
    def create(progid: str) -> App:
        if isinstance(app, Exception):
            raise app
        return app
    client: Any = types.ModuleType("comtypes.client")
    client.CreateObject = create
    gen: Any = types.ModuleType("comtypes.gen.SldWorks")
    for name in ("IModelDoc2", "IAssemblyDoc", "IComponent2", "IMathUtility", "IMathTransform", "IInterferenceDetectionMgr",
                 "IBody2"):
        setattr(gen, name, object())
    with mock.patch.dict(sys.modules, {"comtypes.client": client, "comtypes.gen.SldWorks": gen}):
        return SolidWorksSession(log=lambda _: None)


class SessionTest(unittest.TestCase):
    def setUp(self) -> None:
        patch = mock.patch.object(SolidWorksSession, "_late", staticmethod(late))
        patch.start()
        self.addCleanup(patch.stop)
        self.shaft = Component("3_主轴-1", RigidTransform())
        self.wheel = Component("20_手轮-1", RigidTransform.from_axes((0, 0, -1), (0, 1, 0), (33.5, -30, -40.5)))
        self.screw = Component("4_螺钉M6x10-1", RigidTransform())
        self.mgr = Manager([Interference((self.screw, self.shaft), 8e-8, True)])
        self.asm = Assembly([self.shaft, self.wheel, self.screw], self.mgr)
        self.app = App(self.asm)

    def opened(self) -> SolidWorksSession:
        s = session(self.app)
        s.open_assembly("C:\\tmp\\ZP_cae.SLDASM")
        return s

    def test_opens_read_only_and_closes_only_its_own_document(self) -> None:
        s = self.opened()
        self.assertEqual(self.app.opened[0][1:3], (2, 3))
        s.close()
        s.close()
        self.assertEqual(self.app.closed, ["ZP_cae.SLDASM"])

    def test_wrong_version_refused(self) -> None:
        self.app.revision = "32.5.0"
        with self.assertRaises(SolidWorksUnavailable):
            session(self.app)

    def test_connect_failure_keeps_hresult(self) -> None:
        with self.assertRaises(SolidWorksUnavailable) as cm:
            session(ComError(-2147221005, "无效的类字符串"))
        self.assertEqual(cm.exception.errors[0].hresult, -2147221005)

    def test_open_returning_no_document(self) -> None:
        self.app.doc = None
        with self.assertRaises(SolidWorksUnavailable):
            self.opened()

    def test_interference_via_bridge(self) -> None:
        run = self.opened().interferences()
        self.assertIs(run.status, Status.OK)
        self.assertEqual(run.facts[0].components, ("4_螺钉M6x10-1", "3_主轴-1"))
        self.assertAlmostEqual(run.facts[0].volume_mm3 or 0, 80)
        self.assertTrue(run.facts[0].is_fastener)
        self.assertEqual(self.mgr.done, 1)

    def test_region_box_is_optional(self) -> None:
        for body in (Body(), LateBody()):
            self.mgr.items[0].body = body
            got = self.opened().interferences().facts[0].box
            assert got is not None, type(body)
            for a, b in zip((*got[0], *got[1]), (1, 2, 3, 4, 5, 6), strict=True):
                self.assertAlmostEqual(a, b)
        self.mgr.items[0].body = None
        run = self.opened().interferences()
        self.assertIsNone(run.facts[0].box)
        self.assertIs(run.status, Status.OK, "位置是附加信息，取不到不降级")

    def test_interference_failures_are_reported(self) -> None:
        self.mgr.broken = True
        run = self.opened().interferences()
        self.assertIs(run.status, Status.UNAVAILABLE)
        self.assertEqual(run.errors[-1].hresult, -2147417851)
        self.assertEqual(self.mgr.done, 1, "失败也要退出干涉检测模式")

    def test_count_mismatch_is_partial(self) -> None:
        self.mgr.count = 5
        run = self.opened().interferences()
        self.assertIs(run.status, Status.PARTIAL)
        self.assertEqual(run.errors[0].type, "CountMismatch")

    def test_not_opened(self) -> None:
        self.assertIs(session(self.app).interferences().status, Status.UNAVAILABLE)

    def test_place_unfixes_when_put_is_ignored(self) -> None:
        s = self.opened()
        target = RigidTransform.rotation(EZ, 30, (1, 2, 3))
        self.assertEqual(s.place({"3_主轴-1": target}), ())
        self.assertFalse(self.shaft.fixed)
        dr, dt = s.poses()[0]["3_主轴-1"].max_abs_diff(target)
        self.assertLess(max(dr, dt), 1e-9)

    def test_place_that_never_takes_effect_is_an_error(self) -> None:
        self.shaft.dead = True
        errs = self.opened().place({"3_主轴-1": RigidTransform.translation((1, 0, 0))})
        self.assertEqual(len(errs), 1)
        self.assertIn("未生效", errs[0].message)

    def test_replay_end_to_end(self) -> None:
        s = self.opened()
        t = ThreadingTable()
        res = replay(replay_timeline(t, 5.0, frames=2), t.moving_groups(), s, s)
        self.assertIs(res.status, Status.OK)
        self.assertEqual([f.placed for f in res.frames], [2, 2, 2])
        self.assertLess(max(f.pose_error_mm or 0 for f in res.frames), 1e-9)

    def test_simulation_is_reported_unavailable(self) -> None:
        cap = self.opened().simulation()
        self.assertIs(cap.status, Status.UNAVAILABLE)
        self.assertIn("SldWorks.Simulation", cap.detail)

    def test_component_paths(self) -> None:
        self.assertTrue(self.opened().component_paths()["3_主轴-1"].startswith("C:\\tmp\\parts"))


class PureHelpersTest(unittest.TestCase):
    def test_dynamic_dispatch_raising_com_error_on_unknown_names(self) -> None:
        class Dynamic:
            def __getattr__(self, name: str) -> object:
                raise ComError(-2147352570, "未知名称")

            def __call__(self) -> str:
                raise AssertionError("对象属性不该被当方法调用")

            def QueryInterface(self, iface: object) -> object:
                return self

        class Late:
            def __init__(self) -> None:
                self._oleobj_ = object()                    # pywin32 的 CDispatch 把它放在实例字典里

            def __call__(self) -> str:
                raise AssertionError("对象属性不该被当方法调用")
        for obj in (Dynamic(), Late()):
            holder = types.SimpleNamespace(GetMathUtility=obj, Name2="a", GetTitle=lambda: "t")
            self.assertIs(_get(holder, "GetMathUtility"), obj)
            self.assertEqual((_get(holder, "Name2"), _get(holder, "GetTitle")), ("a", "t"))

    def test_array16_matches_v1_convention(self) -> None:
        """前三个数是局部 X 轴在装配中的像（host/swasm.py data_of(rows)），平移单位 m。"""
        xf = RigidTransform.from_axes((0, 0, -1), (0, 1, 0), (33.5, -30, 13))
        a = to_array16(xf)
        self.assertLess(norm(sub((a[0], a[1], a[2]), (0, 0, -1))), 1e-15)
        self.assertEqual(a[9:13], [0.0335, -0.03, 0.013, 1.0])
        self.assertLess(max(from_array16(a).max_abs_diff(xf)), 1e-12)
        with self.assertRaises(InputError):
            from_array16([1.0] * 5)
        with self.assertRaises(InputError):
            from_array16([*a[:12], 2.0, 0, 0, 0])

    def test_port_error_from_pywin32_style_args(self) -> None:
        self.assertEqual(port_error("x", Exception(-2147352573, "找不到成员")).hresult, -2147352573)
        self.assertIsNone(port_error("x", ValueError("v")).hresult)

    def test_copy_assembly(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            src = Path(d, "src")
            (src / "parts").mkdir(parents=True)
            for name in ("ZP.SLDASM", "38.SLDPRT", "~$38.SLDPRT", "parts/3.SLDPRT", "parts/3.step"):
                (src / name).write_bytes(b"x")
            c = copy_assembly(src / "ZP.SLDASM", Path(d, "tmp"))
            got = sorted(p.relative_to(c.root).as_posix() for p in c.root.rglob("*") if p.is_file())
            self.assertEqual(got, ["38.SLDPRT", "ZP_cae.SLDASM", "parts/3.SLDPRT"])
            self.assertEqual(c.n_parts, 2)
            c.remove()
            self.assertTrue((src / "ZP.SLDASM").exists())
            self.assertFalse(c.root.exists())
            with self.assertRaises(InputError):
                copy_assembly(src / "none.SLDASM", Path(d))


class LayeringTest(unittest.TestCase):
    def test_pure_modules_never_mention_com(self) -> None:
        root = Path(__file__).resolve().parent.parent
        allowed = {root / "adapters" / "solidworks.py"}
        for f in root.rglob("*.py"):
            if f in allowed or "tests" in f.parts:
                continue
            for line in f.read_text(encoding="utf-8").splitlines():
                if line.lstrip().startswith(("import ", "from ")) or "import_module" in line:
                    self.assertFalse(any(k in line for k in ("comtypes", "win32com", "pythoncom")), f"{f}: {line}")

    def test_whole_package_imports_without_com(self) -> None:
        code = ("import sys, swcae.cli, swcae.adapters.solidworks\n"
                "assert not {'comtypes', 'win32com', 'pythoncom'} & set(sys.modules)")
        root = Path(__file__).resolve().parents[2]
        subprocess.run([sys.executable, "-c", code], check=True, cwd=root)

    def test_core_and_geom_do_not_import_upper_layers(self) -> None:
        root = Path(__file__).resolve().parent.parent
        for layer, banned in (("core", ("geom", "analysis", "adapters", "cases", "report")),
                              ("geom", ("analysis", "adapters", "cases", "report"))):
            for f in (root / layer).glob("*.py"):
                text = f.read_text(encoding="utf-8")
                for b in banned:
                    self.assertNotIn(f"swcae.{b}", text, f.name)


if __name__ == "__main__":
    unittest.main()
