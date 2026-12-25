"""解析强度校核库。每个函数返回 CheckResult；公式、单位、假设写在各自 docstring 里。力 N、长度 mm、应力 MPa、力矩 N·mm。"""
from swcae.analysis.strength.bolt import BoltSize, bolt_shear, bolt_tension, max_tightening_torque, preload_from_torque
from swcae.analysis.strength.key import KeySize, key_checks
from swcae.analysis.strength.shaft import shaft_combined, shaft_safety, shaft_torsion, shaft_twist
from swcae.analysis.strength.spring import SpringSpec, spring_checks
from swcae.analysis.strength.thread import ThreadPair, thread_checks
from swcae.analysis.strength.worm import WormForces, WormPair, worm_checks, worm_forces

__all__ = ["BoltSize", "KeySize", "SpringSpec", "ThreadPair", "WormForces", "WormPair", "bolt_shear", "bolt_tension",
           "key_checks", "max_tightening_torque", "preload_from_torque", "shaft_combined", "shaft_safety",
           "shaft_torsion", "shaft_twist", "spring_checks", "thread_checks", "worm_checks", "worm_forces"]
