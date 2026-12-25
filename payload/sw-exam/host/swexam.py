"""swexam —— 试卷建模用的薄助手（宿主机 comtypes）。

在 swauto（已真机验证的 connect / ComSession / 枚举）之上补：
  - 按特征树取基准面（与 UI 语言无关）
  - 草图：直线/中心线/矩形/圆（AddToDB，坐标一律 mm，内部转 m）
  - 特征：拉伸、切除（贯穿）、旋转，每个都带回退链与日志
  - 体积读回、保存 SLDPRT、导出 STEP（多通道 + 落盘轮询）
不走 swauto.comutil.call（那里只放行已登记 API），这里自己记录每次尝试。
"""
from __future__ import annotations

import math
import os
import sys
import time
import traceback
from typing import Any, Callable

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                      # sw-exam
sys.path.insert(0, os.path.join(ROOT, "reference"))

OUT = os.path.join(ROOT, "out")
PARTS = os.path.join(OUT, "parts")

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # type: ignore[attr-defined]
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")   # type: ignore[attr-defined]
except Exception:
    pass


def mm(v: float) -> float:
    return v / 1000.0


def log(*a: Any) -> None:
    print(*a, flush=True)


def wait_file(path: str, timeout: float = 20.0, poll: float = 0.5) -> int:
    last = -1
    t = 0.0
    while t <= timeout:
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        if size > 0 and size == last:
            return size
        last = size
        time.sleep(poll)
        t += poll
    return max(last, 0)


def attempt(label: str, fn: Callable[[], Any]) -> tuple[bool, Any]:
    try:
        r = fn()
        log(f"  [try] {label} -> {short(r)}")
        return True, r
    except Exception as e:
        log(f"  [try] {label} !! {type(e).__name__}: {str(e)[:160]}")
        return False, e


def short(r: Any) -> str:
    s = repr(r)
    return s if len(s) < 120 else s[:117] + "..."


def prop(obj: Any, name: str) -> Any:
    v = getattr(obj, name)
    return v() if callable(v) else v


class SW:
    """一个 SolidWorks 连接 + 当前在建零件。"""

    def __init__(self) -> None:
        from swauto.com import ComSession, comtypes_cast, connect
        from swauto.enums import DocType
        self.DocType = DocType
        self.app = connect(False)
        self.cast = comtypes_cast()
        self.sess = ComSession(self.app, self.cast)
        try:
            log(f"[sw] RevisionNumber = {prop(self.app, 'RevisionNumber')}")
        except Exception as e:
            log(f"[sw] RevisionNumber ?? {e}")
        self.md: Any = None
        self.doc: Any = None
        self._right_sign: int | None = None

    def right_sign(self) -> int:
        """右视基准面草图 +x 方向对应模型 Z 的符号（+1 或 -1）。临时零件探测一次并缓存。"""
        if self._right_sign is not None:
            return self._right_sign
        sign = None
        saved = (self.doc, self.md)
        try:
            self.new_part()
            sm = self.sketch_on("right")
            sk = sm.ActiveSketch
            try:
                xf = self.cast(sk, "ISketch").ModelToSketchTransform
                inv = xf.Inverse()
                mu = self.app.GetMathUtility()
                pt = mu.CreatePoint([0.01, 0.0, 0.0])
                arr = list(self.cast(pt, "IMathPoint").MultiplyTransform(inv).ArrayData)
                log(f"  [probe] right sketch (10,0) -> model {[round(a * 1000, 3) for a in arr]}")
                if abs(arr[2]) > 1e-6:
                    sign = 1 if arr[2] > 0 else -1
            except Exception as e:
                log(f"  [probe] transform method !! {type(e).__name__}: {str(e)[:100]}")
            self.rect(5, 5, 10, 10)
            self.end_sketch()
            self.extrude(2, both=True)
            box = self.body_box()
            log(f"  [probe] quadrant body box = {box}")
            if box is not None:
                s2 = 1 if box[2] + box[5] > 0 else -1
                if sign is None:
                    sign = s2
                elif sign != s2:
                    log(f"  [probe] WARNING transform sign {sign} != box sign {s2}; using box")
                    sign = s2
        except Exception as e:
            log(f"  [probe] failed {type(e).__name__}: {e}")
        finally:
            self.close()
            self.doc, self.md = saved
        self._right_sign = sign if sign is not None else -1
        log(f"[probe] right-plane sketch +x == model {'+' if self._right_sign > 0 else '-'}Z")
        return self._right_sign

    def body_box(self) -> list[float] | None:
        """第一个实体的包围盒 (mm)：[xmin,ymin,zmin,xmax,ymax,zmax]。"""
        try:
            part = self.cast(self.md, "IPartDoc")
            bodies = part.GetBodies2(0, False)
            b = bodies[0] if isinstance(bodies, (list, tuple)) else bodies
            box = list(self.cast(b, "IBody2").GetBodyBox())
            return [round(v * 1000, 4) for v in box]
        except Exception as e:
            log(f"  body_box !! {type(e).__name__}: {str(e)[:100]}")
            try:   # DSH: pywin32 fallback for VT_ARRAY|VT_DISPATCH (comtypes 8201)
                import win32com.client as _wc
                _doc = _wc.Dispatch("SldWorks.Application").ActiveDoc
                _bodies = _doc.GetBodies2(0, False)
                _box = _bodies[0].GetBodyBox()
                return [round(float(v) * 1000, 4) for v in _box]
            except Exception as e2:
                log(f"  body_box pywin32 !! {type(e2).__name__}: {str(e2)[:100]}")
                return None

    # ---------------- 文档 ----------------
    def new_part(self) -> Any:
        tpl = self.sess.default_template(self.DocType.PART)
        log(f"[doc] part template = {tpl}")
        self.doc = self.sess.new_document(self.DocType.PART, tpl)
        self.md = self.doc.raw
        log(f"[doc] new part title = {self.doc.title}")
        return self.md

    def close(self) -> None:
        if self.doc is None:
            return
        try:
            title = str(prop(self.md, "GetTitle"))
            self.app.CloseDoc(title)
            log(f"[doc] closed {title}")
        except Exception as e:
            log(f"[doc] close failed {e}")
        self.doc = None
        self.md = None

    # ---------------- 选择 ----------------
    def features(self) -> list[Any]:
        out = []
        fe = self.md.FirstFeature()
        n = 0
        while fe is not None and n < 5000:
            fe = self.cast(fe, "IFeature")
            out.append(fe)
            fe = fe.GetNextFeature()
            n += 1
        return out

    def feature_types(self) -> list[str]:
        r = []
        for fe in self.features():
            try:
                r.append(f"{fe.Name}:{fe.GetTypeName2()}")
            except Exception:
                r.append("?")
        return r

    def plane(self, which: str) -> Any:
        """which in front/top/right：特征树中前三个 RefPlane。"""
        planes = [fe for fe in self.features() if str(fe.GetTypeName2()) == "RefPlane"]
        idx = {"front": 0, "top": 1, "right": 2}[which]
        return planes[idx]

    def select_plane(self, which: str, append: bool = False, mark: int = 0) -> bool:
        if not append:
            self.md.ClearSelection2(True)
        return bool(self.plane(which).Select2(append, mark))

    # ---------------- 草图 ----------------
    def offset_plane(self, base: str, dist_mm: float) -> Any:
        """与基准面 base 平行、距离 dist 的参考面。尝试读回原点，若方向反了则以 -dist 重建。"""
        def make(d: float) -> Any:
            self.select_plane(base)
            fm = self.md.FeatureManager
            ok, f = attempt(f"InsertRefPlane(8,{d})", lambda: fm.InsertRefPlane(8, mm(abs(d)), 0, 0.0, 0, 0.0)
                            if d >= 0 else fm.InsertRefPlane(8 | 256, mm(-d), 0, 0.0, 0, 0.0))
            if not ok or f is None:
                self.select_plane(base)
                ok, f = attempt("CreatePlaneAtOffset3", lambda: self.md.CreatePlaneAtOffset3(mm(abs(d)), d < 0, True))
            return self.cast(f, "IFeature") if f is not None else None
        f = make(dist_mm)
        if f is None:
            raise RuntimeError(f"offset plane {base} {dist_mm} failed")
        pos = self.plane_origin(f)
        log(f"  [plane] {base}+{dist_mm} origin={pos}")
        axis = {"front": 2, "top": 1, "right": 0}[base]
        if pos is not None and dist_mm != 0 and pos[axis] * dist_mm < 0:
            log("  [plane] direction reversed -> rebuild with flipped sign")
            f2 = make(-dist_mm)
            if f2 is not None:
                log(f"  [plane] rebuilt origin={self.plane_origin(f2)}")
                return f2
        return f

    def plane_origin(self, fe: Any) -> tuple[float, float, float] | None:
        """参考面变换的平移部分（mm）。"""
        try:
            rp = self.cast(fe.GetSpecificFeature2(), "IRefPlane")
            arr = list(prop(rp, "Transform").ArrayData)
            return (arr[9] * 1000, arr[10] * 1000, arr[11] * 1000)
        except Exception as e:
            log(f"  [plane] origin readback !! {type(e).__name__}: {str(e)[:80]}")
            return None

    def sketch_on(self, which: Any) -> Any:
        if isinstance(which, str):
            ok = self.select_plane(which)
        else:
            self.md.ClearSelection2(True)
            ok = bool(which.Select2(False, 0))
        sm = self.md.SketchManager
        sm.InsertSketch(True)
        try:
            sm.AddToDB = True
        except Exception:
            pass
        log(f"[sketch] on {which} (select={ok})")
        return sm

    def end_sketch(self) -> Any:
        sm = self.md.SketchManager
        try:
            sm.AddToDB = False
        except Exception:
            pass
        sk = sm.ActiveSketch
        sm.InsertSketch(True)
        return sk

    def line(self, x1: float, y1: float, x2: float, y2: float) -> Any:
        return self.md.SketchManager.CreateLine(mm(x1), mm(y1), 0.0, mm(x2), mm(y2), 0.0)

    def centerline(self, x1: float, y1: float, x2: float, y2: float) -> Any:
        return self.md.SketchManager.CreateCenterLine(mm(x1), mm(y1), 0.0, mm(x2), mm(y2), 0.0)

    def polyline(self, pts: list[tuple[float, float]], close: bool = True) -> None:
        seq = pts + [pts[0]] if close else pts
        for (a, b), (c, d) in zip(seq, seq[1:]):
            self.line(a, b, c, d)

    def rect(self, x1: float, y1: float, x2: float, y2: float) -> None:
        try:
            self.md.SketchManager.CreateCornerRectangle(mm(x1), mm(y1), 0.0, mm(x2), mm(y2), 0.0)
        except NotImplementedError:
            pass                          # 8201：实体已建（rules 已记录）

    def arc(self, cx: float, cy: float, x1: float, y1: float, x2: float, y2: float, ccw: bool = True) -> Any:
        return self.md.SketchManager.CreateArc(mm(cx), mm(cy), 0.0, mm(x1), mm(y1), 0.0,
                                               mm(x2), mm(y2), 0.0, 1 if ccw else -1)

    def obround(self, length: float, width: float) -> None:
        """长圆（A 型键）：中心在原点，沿 sx 方向。"""
        a, h = (length - width) / 2, width / 2
        self.line(-a, -h, a, -h)
        self.arc(a, 0, a, -h, a, h, True)
        self.line(a, h, -a, h)
        self.arc(-a, 0, -a, h, -a, -h, True)

    def circle(self, cx: float, cy: float, r: float) -> Any:
        return self.md.SketchManager.CreateCircleByRadius(mm(cx), mm(cy), 0.0, mm(r))

    def loops(self, loops: list[Any]) -> None:
        """loops 元素：[(x,y),...] 多边形 或 ("circle", cx, cy, r)。
        多边形中可夹 ("arc", cx, cy, x, y, ccw)：从上一点画圆弧到 (x,y)；末段若不回到首点则补直线。"""
        for lp in loops:
            if isinstance(lp, tuple) and lp and lp[0] == "circle":
                self.circle(lp[1], lp[2], lp[3])
                continue
            items = list(lp)
            if not any(isinstance(it, tuple) and len(it) == 6 and it[0] == "arc" for it in items):
                self.polyline(items, close=True)
                continue
            first = items[0]
            prev = first
            for it in items[1:]:
                if isinstance(it, tuple) and len(it) == 6 and it[0] == "arc":
                    _, cx, cy, x, y, ccw = it
                    self.arc(cx, cy, prev[0], prev[1], x, y, bool(ccw))
                    prev = (x, y)
                else:
                    self.line(prev[0], prev[1], it[0], it[1])
                    prev = it
            if abs(prev[0] - first[0]) > 1e-9 or abs(prev[1] - first[1]) > 1e-9:
                self.line(prev[0], prev[1], first[0], first[1])

    def select_sketch(self, sk: Any, mark: int = 0) -> bool:
        self.md.ClearSelection2(True)
        try:
            fe = self.cast(sk, "IFeature")
            return bool(fe.Select2(False, mark))
        except Exception as e:
            log(f"  select_sketch failed {e}")
            return False

    # ---------------- 特征 ----------------
    def extrude(self, depth_mm: float, flip: bool = False, both: bool = False) -> Any:
        fm = self.md.FeatureManager
        d = mm(depth_mm)
        ok, f = attempt("FeatureExtrusion2", lambda: fm.FeatureExtrusion2(
            True, flip, False, 6 if both else 0, 0, d, d,
            False, False, False, False, 0.0, 0.0,
            False, False, False, False,
            True, True, True, 0, 0.0, False))
        self.md.EditRebuild3()
        return f if ok else None

    def _cut(self, sd: bool, t1: int, t2: int, d1: float, d2: float, label: str) -> Any:
        fm = self.md.FeatureManager
        args26 = (sd, False, False, t1, t2, d1, d2,
                  False, False, False, False, 0.0, 0.0,
                  False, False, False, False, False,
                  True, True, True, True, False, 0, 0.0, False)
        ok, f = attempt(f"FeatureCut4[{label}]", lambda: fm.FeatureCut4(*args26, False))
        if not ok or f is None:
            ok, f = attempt(f"FeatureCut3[{label}]", lambda: fm.FeatureCut3(*args26))
        self.md.EditRebuild3()
        return f if ok else None

    def cut_through(self, both: bool = True) -> Any:
        """贯穿切除（默认双向贯穿，免判方向）。swEndCondThroughAll=1。"""
        return self._cut(not both, 1, 1 if both else 0, 0.01, 0.01, "through")

    def cut_draft(self, flip: bool, draft_deg: float, outward: bool) -> Any:
        """单向贯穿 + 拔模切除（用拔模侧面精确生成斜平面）。"""
        fm = self.md.FeatureManager
        a = math.radians(draft_deg)
        args = (True, flip, False, 1, 0, 0.01, 0.01,
                draft_deg > 1e-6, False, outward, False, a, 0.0,
                False, False, False, False, False,
                True, True, True, True, False, 0, 0.0, False, False)
        ok, f = attempt(f"FeatureCut4[draft {draft_deg:.2f} flip={flip} out={outward}]",
                        lambda: fm.FeatureCut4(*args))
        self.md.EditRebuild3()
        return f if ok else None

    def cut_draft2(self, flip: bool, draft_deg: float, out1: bool) -> Any:
        """双向贯穿 + 拔模切除：两侧拔模方向相反（out2 = not out1），从中间面出发生成一张完整斜平面。"""
        fm = self.md.FeatureManager
        a = math.radians(draft_deg)
        args = (False, flip, False, 1, 1, 0.01, 0.01,
                True, True, out1, not out1, a, a,
                False, False, False, False, False,
                True, True, True, True, False, 0, 0.0, False, False)
        ok, f = attempt(f"FeatureCut4[2dir draft {draft_deg:.2f} flip={flip} out1={out1}]",
                        lambda: fm.FeatureCut4(*args))
        self.md.EditRebuild3()
        return f if ok else None

    # ---------------- 装饰螺纹线（R5 探针：IModelDoc2.InsertCosmeticThread + 先选圆形边 可用） ----------------
    def all_features(self) -> list[Any]:
        """顶层特征 + 一级子特征（装饰螺纹线挂在拉伸/旋转特征下面）。"""
        out = []
        for fe in self.features():
            out.append(fe)
            try:
                sub = fe.GetFirstSubFeature()
                k = 0
                while sub is not None and k < 200:
                    sub = self.cast(sub, "IFeature")
                    out.append(sub)
                    sub = sub.GetNextSubFeature()
                    k += 1
            except Exception:
                pass
        return out

    def cthreads(self) -> dict[str, Any]:
        r = {}
        for fe in self.all_features():
            try:
                if str(fe.GetTypeName2()) == "CosmeticThread":
                    r[str(fe.Name)] = fe
            except Exception:
                pass
        return r

    def select_edge_at(self, p_mm: tuple[float, float, float]) -> bool:
        self.md.ClearSelection2(True)
        try:
            return bool(self.md.Extension.SelectByID2("", "EDGE", mm(p_mm[0]), mm(p_mm[1]), mm(p_mm[2]),
                                                      False, 0, None, 0))
        except Exception as e:
            log(f"  select edge !! {e}")
            return False

    def circle_edges_of_face(self, face: Any) -> list[tuple[Any, list[float], float]]:
        out = []
        lp = face.GetFirstLoop()
        nl = 0
        while lp is not None and nl < 200:
            nl += 1
            lp = self.cast(lp, "ILoop2")
            ce = self.cast(lp.GetFirstCoEdge(), "ICoEdge")
            first_edge = None
            for _ in range(200):
                edge = self.cast(ce.GetEdge(), "IEdge")
                cv = self.cast(edge.GetCurve(), "ICurve")
                if cv.IsCircle():
                    p = list(cv.CircleParams)
                    c = [round(v * 1000, 4) for v in p[:3]]
                    key = (tuple(c), round(p[6] * 1000, 4))
                    if first_edge == key:
                        break
                    first_edge = first_edge or key
                    out.append((edge, c, p[6] * 1000))
                ce = self.cast(ce.GetNext(), "ICoEdge")
                if ce is None:
                    break
            lp = lp.GetNext()
        return out

    def select_circle_via_face(self, face_pt: tuple[float, float, float], center: tuple[float, float, float],
                               r: float) -> bool:
        """SelectByID2 选不中边时：选附近一个面 → 取其实体 → 遍历实体所有面的 Loop→CoEdge→Edge
        （单对象链，无 8201 数组）找圆心/半径匹配的圆形边并 IEntity.Select4；找不到则打印最近的候选。"""
        self.md.ClearSelection2(True)
        try:
            if not self.md.Extension.SelectByID2("", "FACE", mm(face_pt[0]), mm(face_pt[1]), mm(face_pt[2]),
                                                 False, 0, None, 0):
                log(f"  [cthread] no face at {face_pt}")
                return False
            face0 = self.cast(self.md.SelectionManager.GetSelectedObject6(1, -1), "IFace2")
            body = self.cast(face0.GetBody(), "IBody2")
            cands = []
            f = body.GetFirstFace()
            nf = 0
            while f is not None and nf < 3000:
                nf += 1
                f = self.cast(f, "IFace2")
                for edge, c, rr in self.circle_edges_of_face(f):
                    d = max(abs(a - b) for a, b in zip(c, center))
                    if d < 0.01 and abs(rr - r) < 0.01:
                        self.md.ClearSelection2(True)
                        ok = bool(self.cast(edge, "IEntity").Select4(False, None))
                        log(f"  [cthread] edge found by body scan (faces={nf}, select={ok})")
                        return ok
                    cands.append((d + abs(rr - r), c, round(rr, 3)))
                f = f.GetNextFace()
            cands.sort(key=lambda t: t[0])
            log(f"  [cthread] body scan {nf} faces, no circle at {center} r={r}; nearest {cands[:4]}")
        except Exception as e:
            log(f"  [cthread] body scan !! {type(e).__name__}: {str(e)[:100]}")
        return False

    def cthread_data(self, fe: Any) -> dict:
        try:
            d = self.cast(fe.GetDefinition(), "ICosmeticThreadFeatureData")
            out = {}
            for k in ("Diameter", "BlindDepth", "EndCondition", "ThreadCallout"):
                try:
                    v = prop(d, k)
                    out[k] = round(v * 1000, 4) if isinstance(v, float) else v
                except Exception:
                    pass
            return out
        except Exception as e:
            return {"err": f"{type(e).__name__}: {str(e)[:60]}"}

    def cosmetic_thread(self, p_mm: tuple[float, float, float], dia: float, length: float, note: str,
                        fallback: tuple | None = None) -> dict | None:
        """在过点 p 的圆形边上加装饰螺纹线：外螺纹 dia=小径，内螺纹 dia=大径；length=螺纹长度（盲孔/盲段）。
        读回 ICosmeticThreadFeatureData；若 SW 把两个数值参数含义对调，自动删掉按对调重做并记住。"""
        swap = getattr(self, "_ct_swap", None)
        for attempt_swap in ([swap] if swap is not None else [False, True]):
            before = set(self.cthreads())
            if not self.select_edge_at(p_mm) and not (fallback and self.select_circle_via_face(*fallback)):
                log(f"  [cthread] no edge at {p_mm}")
                return None
            a, b = (length, dia) if attempt_swap else (dia, length)
            try:
                self.md.InsertCosmeticThread(0, mm(a), mm(b), note)
            except Exception as e:
                log(f"  [cthread] InsertCosmeticThread !! {type(e).__name__}: {str(e)[:100]}")
                return None
            self.md.ClearSelection2(True)
            new = [fe for n, fe in self.cthreads().items() if n not in before]
            if not new:
                log(f"  [cthread] {note} at {p_mm}: no feature created")
                return None
            data = self.cthread_data(new[0])
            data["name"] = str(new[0].Name)
            dd = data.get("Diameter")
            if swap is None and isinstance(dd, float) and abs(dd - dia) > 1e-3 and abs(dd - length) < 1e-3:
                log(f"  [cthread] parameter order swapped ({data}); redo")
                self.delete_feature(new[0], absorbed=False)
                continue
            if swap is None and isinstance(dd, float) and abs(dd - dia) < 1e-3:
                self._ct_swap = attempt_swap
            log(f"  [cthread] {note} at {p_mm} -> {data}")
            return data
        return None

    def delete_feature(self, fe: Any, absorbed: bool = True) -> bool:
        """删除特征（及其吸收的草图）。"""
        self.md.ClearSelection2(True)
        try:
            self.cast(fe, "IFeature").Select2(False, 0)
        except Exception as e:
            log(f"  delete select !! {e}")
            return False
        ok, r = attempt("DeleteSelection2", lambda: self.md.Extension.DeleteSelection2(1 if absorbed else 0))
        if not ok or not r:
            ok, r = attempt("EditDelete", lambda: self.md.EditDelete())
        self.md.EditRebuild3()
        return bool(ok)

    def undo(self) -> None:
        attempt("EditUndo2(1)", lambda: self.md.EditUndo2(1))
        self.md.EditRebuild3()

    def cut_mid(self, depth_mm: float) -> Any:
        """两侧对称切除（swEndCondMidPlane=6），总深 depth。"""
        return self._cut(True, 6, 0, mm(depth_mm), mm(depth_mm), f"mid {depth_mm}")

    def revolve(self, angle_deg: float = 360.0, cut: bool = False, mid: bool = False) -> Any:
        """草图内含中心线 + 封闭轮廓，草图须处于选中状态。cut=True 为旋转切除。"""
        fm = self.md.FeatureManager
        a = math.radians(angle_deg)
        ok, f = attempt(f"FeatureRevolve2(cut={cut})", lambda: fm.FeatureRevolve2(
            True, True, False, cut, False, False, 6 if mid else 0, 0, a, 0.0,
            False, False, 0.0, 0.0, 0, 0.0, 0.0, True, True, True))
        if (not ok or f is None) and not cut and not mid:
            ok, f = attempt("FeatureRevolve", lambda: fm.FeatureRevolve(
                a, False, 0.0, 0, 0, True, True, True))
        self.md.EditRebuild3()
        return f if ok else None

    # ---------------- 读回 ----------------
    def volume_mm3(self) -> float | None:
        ext = self.md.Extension
        ok, mp = attempt("CreateMassProperty", lambda: ext.CreateMassProperty())
        if ok and mp is not None:
            for obj in (mp, self.cast(mp, "IMassProperty")):
                try:
                    return float(prop(obj, "Volume")) * 1e9
                except Exception as e:
                    log(f"  MassProperty.Volume !! {e}")
        ok, arr = attempt("GetMassProperties2", lambda: ext.GetMassProperties2(1, 0, False))
        if ok:
            v = arr[0] if isinstance(arr, tuple) and arr and isinstance(arr[0], (list, tuple)) else arr
            try:
                return float(v[3]) * 1e9
            except Exception as e:
                log(f"  GetMassProperties2 parse !! {e}")
        return None

    # ---------------- 保存/导出 ----------------
    def save(self, path: str) -> int:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not release(self.app, path):
            ok, _ = attempt("SaveAs3 overwrite", lambda: self.md.SaveAs3(path, 0, 1))
            size = wait_file(path, timeout=30)
            log(f"[save] {path} overwrite size={size}")
            return size
        r = self.sess.save_as(self.doc, path)
        log(f"[save] {path} ok={r.ok} size={r.size} api={r.api}")
        return r.size if r.ok else 0

    def export(self, path: str) -> tuple[int, str]:
        """按扩展名导出（.step/.stp/.dwg/.dxf…）。逐个通道尝试，以文件落盘为准。"""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        md = self.md
        channels: list[tuple[str, Callable[[], Any]]] = [
            ("Extension.SaveAs(6 args)", lambda: md.Extension.SaveAs(path, 0, 1, None, 0, 0)),
            ("Extension.SaveAs(4 args)", lambda: md.Extension.SaveAs(path, 0, 1, None)),
            ("SaveAs3(path,0,2)", lambda: md.SaveAs3(path, 0, 2)),
            ("SaveAs(path)", lambda: md.SaveAs(path)),
        ]
        for name, fn in channels:
            if os.path.exists(path):
                os.remove(path)
            ok, _ = attempt(name, fn)
            if not ok:
                continue
            size = wait_file(path, timeout=20)
            if size > 0:
                log(f"[export] {path} size={size} via {name}")
                return size, name
        log(f"[export] FAILED {path}")
        return 0, ""


def sw_proc_snapshot() -> str:
    """列出 SOLIDWORKS 相关进程及窗口标题（崩溃时会出现崩溃报告/WerFault 窗口），用于区分“挂起”与“崩溃”。"""
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/V", "/FO", "CSV"], capture_output=True, text=True,
                             errors="replace", timeout=30).stdout
        rows = [ln for ln in out.splitlines()
                if any(k in ln.lower() for k in ("sldworks", "solidworks", "werfault", "crash", "swc"))]
        return "\n".join(rows) if rows else "(no SOLIDWORKS process -> SW is gone / crashed)"
    except Exception as e:
        return f"(tasklist failed: {e})"


def watchdog(seconds: float, tag: str) -> None:
    """防挂死：主线程卡在 COM 调用（如隐藏对话框）超过 seconds 时，打印日志并强制退出（退出码 3）。"""
    import threading

    def _fire() -> None:
        log(f"[watchdog] {tag}: no completion after {seconds:.0f}s -> forced exit 3 (SW crashed or modal dialog)")
        log("[watchdog] SW processes/windows:\n" + sw_proc_snapshot())
        log(f"RESULT FAIL watchdog {tag}")
        sys.stdout.flush()
        os._exit(3)
    t = threading.Timer(seconds, _fire)
    t.daemon = True
    t.start()


def silent_save(md: Any, path: str) -> tuple[bool, Any]:
    """静默另存（swSaveAsOptions_Silent=1），避免旧 SaveAs 弹“保存引用文档？”等模态框而挂死。"""
    ok, r = attempt("Extension.SaveAs(silent)", lambda: md.Extension.SaveAs(path, 0, 1, None, 0, 0))
    if not ok:
        ok, r = attempt("SaveAs3(silent)", lambda: md.SaveAs3(path, 0, 1))
    return ok, r


def release(app: Any, path: str) -> bool:
    """删除将被覆盖的自家输出文件；被占用（上一轮残留打开的同名文档）时先 CloseDoc 该文档再删。"""
    if not os.path.exists(path):
        return True
    for _ in range(2):
        try:
            os.remove(path)
            return True
        except PermissionError:
            for t in (os.path.basename(path), path):
                try:
                    app.CloseDoc(t)
                except Exception:
                    pass
            time.sleep(1.0)
    log(f"  [release] {path} still locked; SaveAs will overwrite in place")
    return False


def step_header_ok(path: str) -> bool:
    try:
        with open(path, "rb") as fh:
            head = fh.read(64)
        return head.startswith(b"ISO-10303-21")
    except OSError:
        return False


def run_case(name: str, fn: Callable[[], bool]) -> bool:
    log(f"\n===== {name} =====")
    try:
        ok = bool(fn())
    except Exception:
        traceback.print_exc(file=sys.stdout)
        ok = False
    log(f"[CASE] {name} {'PASS' if ok else 'FAIL'}")
    return ok
