"""RetainingRing（KISSsoft M050 挡圈/卡簧）金样与 Seeger 曲线收割器。

两个子命令（幂等重跑，失败不覆盖旧档）：

- ``golden``：官方算例 09 Shaft Ring / 10 Bore Ring + 文件变体
  （UTF-16 ``key=value¶`` 行尾、锚定行首替换、绝对路径 LoadFile）→
  ``CalculateRetVal`` 唯一判据 → ``GetVar`` 全变量收割 → 一次性写
  ``tests/golden/retaining_ring/kisssoft_m50.json``。
- ``curves``：经 ``CallFunc('SizeLoadFactor')`` / ``CallFunc('SizeDishingAngle')``
  驱动 KISSsoft sizing 函数，稠密扫 q(n/t)（0.001 步）与 psi(d1)（0.1 步），
  抽稀到内嵌网格（q 0.002 步 / psi 0.1 步）写
  ``tools/data/seeger/q_curve.json`` / ``psi_curve.json``（seed 源，
  ``tools/gen_seeger_seeds.py`` 入库）。

M050 口径（COM 实证，2026-10-21；公式链全部机器精度级反推确认）：

- ``t = |d1−d2|/2``（算期派生，SetVar 不可写）；``ts = t∓(h−g)``（轴减孔加）；
- ``h``：``isHinput=true`` 时为手输值，否则 ``g+0.05``；
- ``AN = π/4·|d1²−d2²|``；``FN = 200·AN/(q·safety)``（200 为固定许用应力，
  不随材料变——DBID 换材料见证）；
- ``FNs = p·Rp_槽·AN·ts/(q·t·safety)``，Rp_槽 取 **槽侧材料 mat.Rp**
  （mat_rp350 / mat_rm1000_rp900 变体机器精度实证；挡圈侧 matSeeger.Rm/Rp
  惰性——FN 的 200 为固定常数，不随任何材料字段）；
- ``K = π·ER·s³/6·log(1+2bm/y)``：Type1 z=0.25b、y=d2；Type2 z=0.3b、
  y=d2−2bm；**ER 即挡圈材料 matSeeger.E**（mat_ring_e_half 案 E→103000
  时 K/FR/FRg 精确减半，COM 实证线性缩放；槽侧 mat.E 惰性——
  mat_groove_e_half 案输出与 official_shaft 全同；m050.ER 是死字段，
  SetVar/GetVar 均无效）；
- ``FR = ψ·K/(h·safety)``；``FRg = ψ·K/((g+0.05)·safety)``（h 手输时 FRg 仍走
  g+0.05——manual_h 案见证）；
- ``nabl = 37.2e6·b/(b+d2)²·√((d2−d3)/(d3+b))``（仅轴卡；孔卡恒 0）；
- ``q``/``psi``/``p`` 是 **sizing 期定型、文件存储** 的输入：Calculate 不重算；
  ``CallFunc('SizeLoadFactor')`` 按 n/t 重算 q **与 p**——p 规则机器精度实证
  ``p = min(1, n/(3t))``（8 点曲线含钳位与比值-only 见证，tmp/p_curve.json；
  sized_shaft_n2 / sized_bore_n3 金样 p=2/3 即由此来；手输 p=2/3 表并联
  挡圈数，FNs 线性倍数）；``CallFunc('SizeDishingAngle')`` 按 d1 重算 psi
  （只调 SizeLoadFactor 不调它时 CalculateRetVal 判废）；
  图表函数为内核密集数字化曲线（排除稀疏样条/多项式/有理式，见
  docs/specs/retaining-ring-m50.md），故曲线以稠密网格 + PCHIP 内嵌；
  域：q∈[0.8,4.0]、psi∈[5.0,80]（d1≥80 饱和 0.255 rad），域外拒绝重算；
- 惰性字段：mu / isSicherung / isPfromSizing（输出零影响，inert_* 见证案）；
  l 仅为有效性守卫（结果公式无关，窗口规则未完全复原，组件不复现）。

金样案 q/psi 口径：``sized_*`` 案在文件变体后 CallFunc 重定型（记录重构
值，与官方案例文件存储值有 1e-10 级版本差）；其余案用文件存储值。
"""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import pyffalo_root

ROOT = pyffalo_root.repo_root()
sys.path.insert(0, str(ROOT / "src"))

KS_EXAMPLE = Path(r"C:\KISSsoft 2026\example")
CASES_DIR = ROOT / "tmp" / "m50_harvest_cases"
GOLDEN = ROOT / "tests" / "golden" / "retaining_ring" / "kisssoft_m50.json"
SEED_DIR = ROOT / "tools" / "data" / "seeger"

_BASES = {"shaft": "09 Shaft Ring.M50", "bore": "10 Bore Ring.M50"}

# ---------------------------------------------------------------- 金样案集
# (name, base, changes, sized)——sized=True 时装载后 CallFunc 重定型 q/psi
CASES: list[tuple[str, str, list[tuple[str, object]], bool]] = [
    ("official_shaft", "shaft", [], False),
    ("official_bore", "bore", [], False),
    # sizing 重构案（n 或 d1 变 → CallFunc 重定型）
    ("sized_shaft_n2", "shaft", [("m050.n", 2.0)], True),
    # 离网格 q 背书（code-review m7）：n/t=2.713 不在 0.002 内嵌网格上，
    # PCHIP 离网格保真 3.6e-10 < 金样 rtol 1e-9 → auto 仍应机器级命中
    ("sized_shaft_n2713", "shaft", [("m050.n", 2.713)], True),
    ("sized_shaft_n45", "shaft", [("m050.n", 4.5)], True),
    ("sized_bore_n3", "bore", [("m050.n", 3.0)], True),
    ("sized_shaft_d1_45", "shaft",
     [("m050.d1", 45.0), ("m050.d2", 43.0), ("m050.d3", 42.0),
      ("m050.l", 47.0), ("m050.n", 4.0)], True),
    # 手输见证（isQfromSizing/isPfromSizing=false：q/psi 纯手输直通）
    ("manual_q_shaft", "shaft",
     [("m050.isQfromSizing", "false"), ("m050.q", 1.8)], False),
    ("manual_psi_shaft", "shaft", [("m050.psi", 0.15)], False),
    # h 手输（ts/FR 分流；FRg 仍走 g+0.05 见证）
    ("manual_h_shaft", "shaft",
     [("m050.isHinput", "true"), ("m050.h", 2.5)], False),
    ("manual_h_bore", "bore",
     [("m050.isHinput", "true"), ("m050.h", 3.0)], False),
    # p / safety 倍数链
    ("p2_shaft", "shaft", [("m050.p", 2)], False),
    ("p3_bore", "bore", [("m050.p", 3)], False),
    ("safety2_shaft", "shaft", [("m050.safety", 2.0)], False),
    ("safety15_bore", "bore", [("m050.safety", 1.5)], False),
    # 几何单因子（t/ts/AN/K/nabl 链）
    ("geom_shaft_d2_35", "shaft", [("m050.d2", 35.0), ("m050.d3", 34.2)], False),
    ("geom_shaft_d3_34", "shaft", [("m050.d3", 34.0)], False),
    ("geom_shaft_b5", "shaft", [("m050.b", 5.0)], False),
    ("geom_shaft_s2", "shaft", [("m050.s", 2.0)], False),
    ("geom_shaft_g1", "shaft", [("m050.g", 1.0)], False),
    ("geom_bore_d2_55", "bore", [("m050.d2", 55.0), ("m050.d3", 56.0),
                                 ("m050.l", 52.0)], False),
    ("geom_bore_b5_5", "bore", [("m050.b", 5.5)], False),
    # 材料分流见证（文件变体 + DBID=0 防装载重解析覆盖——probe_mat8 实证：
    # 有效 DBID 会在算期把 Rm/Rp/E 重解析回库值；DBID=0→19999 自定义材料
    # 保住文件值）：**FNs 用槽侧材料 mat.Rp**（mat_rp350→FNs 精确 ×350/490、
    # mat_rm1000_rp900→×900/490）；**K 用挡圈侧 matSeeger.E**
    #（mat_ring_e_half→K/FR/FRg 精确减半，2026-10-22 实证推翻「硬编
    # 206000」旧口径）；FN 恒 200 固定许用应力，不随任何材料字段。
    ("mat_ring_rp350_inert", "shaft", [("m050.matSeeger.DBID", 0),
                                       ("m050.matSeeger.Rp", 350.0)], False),
    ("mat_groove_rp350", "shaft", [("m050.mat.DBID", 0),
                                   ("m050.mat.Rp", 350.0)], False),
    ("mat_ring_e_half", "shaft", [("m050.matSeeger.DBID", 0),
                                  ("m050.matSeeger.E", 103000.0)], False),
    ("mat_groove_e_half", "shaft", [("m050.mat.DBID", 0),
                                    ("m050.mat.E", 103000.0)], False),
    # 惰性字段见证（输出应与 official_shaft 全同）
    ("inert_mu", "shaft", [("m050.mu", 0.4)], False),
    ("inert_circlip", "shaft", [("m050.isSicherung", "false")], False),
    ("inert_psizing", "shaft", [("m050.isPfromSizing", "true")], False),
]

#: 收割变量名录（输入回显 + 派生 + 结果 + 材料）
VARS = [
    "m050.isRingForShaft", "m050.d1", "m050.d2", "m050.d3", "m050.n",
    "m050.b", "m050.s", "m050.g", "m050.l", "m050.q", "m050.psi",
    "m050.h", "m050.p", "m050.safety", "m050.t", "m050.ts",
    "m050.mat.DBID", "m050.mat.Rm", "m050.mat.Rp", "m050.mat.E",
    "m050.matSeeger.DBID", "m050.matSeeger.Rm", "m050.matSeeger.Rp",
    "m050.matSeeger.E",
    "m050.AN", "m050.K", "m050.FN", "m050.FNs", "m050.FR", "m050.FRg",
    "m050.nabl",
]


def _setkey(text: str, key: str, val) -> str:
    """锚定行首替换（替换串走 lambda——值不按 re 替换模板转义）。"""
    if isinstance(val, bool):
        val = "true" if val else "false"
    text, n = re.subn(rf"^{re.escape(key)}=[^¶\r\n]*¶",
                      lambda _m: f"{key}={val}¶", text, flags=re.MULTILINE)
    if n != 1:
        raise SystemExit(f"变体键 {key} 替换 {n} 处（应为 1）")
    return text


def _getvar(ksoft, name: str):
    """COM 变量归一化：异常 / None / 空串 → None；数值串 → float。"""
    try:
        raw = ksoft.GetVar(name)
    except Exception:
        return None
    if raw is None or raw == "":
        return None
    s = str(raw).rstrip("¶").strip()
    try:
        return float(s)
    except ValueError:
        return s


def _open(ksoft, path: Path):
    ksoft.LoadFile(str(path))
    if not ksoft.CalculateRetVal():
        raise SystemExit(f"{path.name}: CalculateRetVal=False（基座须可算）")


# ---------------------------------------------------------------- golden


def harvest_golden() -> int:
    import win32com.client as client

    texts = {n: (KS_EXAMPLE / f).read_text("utf-16")
             for n, f in _BASES.items()}
    CASES_DIR.mkdir(parents=True, exist_ok=True)
    ksoft = client.Dispatch("KISSsoftCOM.KISSsoft")
    cases: dict[str, dict] = {}
    try:
        ksoft.SetSilentMode(True)
        ksoft.GetModule("M050", True)
        for idx, (name, base, changes, sized) in enumerate(CASES, start=1):
            t = texts[base]
            for key, val in changes:
                t = _setkey(t, key, val)
            case = CASES_DIR / f"m50_{idx:03d}_{name}.M50"
            case.write_text(t, "utf-16")
            ksoft.LoadFile(str(case))
            if sized:
                # sizing 重构：按当前 n/d1 重定型 q/psi（记录重构值口径）
                ksoft.CallFunc("SizeLoadFactor")
                ksoft.CallFunc("SizeDishingAngle")
            if not ksoft.CalculateRetVal():
                raise SystemExit(f"[{name}] CalculateRetVal=False（金样案须全部可算）")
            expect = {v: _getvar(ksoft, v) for v in VARS}
            for key in ("m050.FN", "m050.FNs", "m050.FR", "m050.FRg",
                        "m050.K", "m050.AN", "m050.q", "m050.psi",
                        "m050.t", "m050.ts", "m050.h"):
                if expect[key] is None:
                    raise SystemExit(f"[{name}] 结果变量 {key} 为空")
            if expect["m050.FN"] <= 0:
                raise SystemExit(f"[{name}] FN={expect['m050.FN']} 非正")
            cases[name] = {"file": _BASES[base],
                           "changes": [[k, v] for k, v in changes],
                           "sized": sized,
                           "expect": expect}
            print(f"[{idx:02d}/{len(CASES)}] {name}: FN={expect['m050.FN']:.6g} "
                  f"FNs={expect['m050.FNs']:.6g} FR={expect['m050.FR']:.6g} "
                  f"q={expect['m050.q']:.6g}")
    finally:
        try:
            ksoft.ReleaseModule()
        except Exception:
            pass  # noqa: S110 —— 释放失败不带走收割结果
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps({
        "source": "KISSsoft 2026 M050 official examples 09 Shaft Ring / "
                  "10 Bore Ring + file variants (COM GetVar, "
                  "CalculateRetVal-gated), 2026-10-21",
        "note": "单位：几何 mm、力 N、转速 rpm、psi rad。公式链（COM "
                "机器精度级实证）：t=|d1−d2|/2；ts=t∓(h−g)（轴减孔加）；h "
                "手输(isHinput)否则 g+0.05；AN=π/4·|d1²−d2²|；FN=200·AN/"
                "(q·S)（200 固定许用应力，与材料无关）；FNs=p·Rp_槽·AN·"
                "ts/(q·t·S)（Rp_槽=mat.Rp 槽侧材料屈服，DBID=0 变体实证；"
                "挡圈侧 matSeeger.Rm/Rp 惰性）；"
                "K=π·ER·s³/6·log(1+2bm/y)（ER=挡圈材料 matSeeger.E——"
                "mat_ring_e_half 案 E→103000 时 K/FR/FRg 精确减半，COM "
                "实证线性缩放；槽侧 mat.E 惰性；m050.ER 死字段；Type1 "
                "z=0.25b y=d2，Type2 z=0.3b y=d2−2bm）；FR=ψ·K/(h·S)；"
                "FRg=ψ·K/((g+0.05)·S)（恒走 g+0.05）；nabl=37.2e6·b/(b+d2)²"
                "·√((d2−d3)/(d3+b)) 仅轴卡。q/psi 为 sizing 期定型存储输入"
                "（Calculate 不重算；sized_* 案经 CallFunc SizeLoadFactor/"
                "SizeDishingAngle 重构）；图表曲线为内核密集数字化（域 "
                "q∈[0.8,4] / psi∈[5,80]，psi≥80 饱和 0.255 rad），pyffalo "
                "以稠密网格+PCHIP 内嵌（tools/data/seeger/）。mu/"
                "isSicherung/isPfromSizing 惰性（inert_* 案输出与 "
                "official_shaft 全同）；l 仅有效性守卫、不进结果公式，"
                "组件不复现其窗口。",
        "harvest": "python scripts/gen_retaining_ring_m50_kisssoft.py golden"
                   "（kisssoft-golden skill；仓根运行）",
        "cases": cases,
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"金样落盘：{GOLDEN}（{len(cases)} 案）")
    return 0


# ---------------------------------------------------------------- curves

#: 内嵌网格（抽稀目标）：q 0.002 步（1601 点，PCHIP 保真 3.6e-10）、
#: psi 0.1 步（751 点，网格点=收割原网格精确）
Q_GRID = (0.8, 4.0, 0.002)
PSI_GRID = (5.0, 80.0, 0.1)


def _frange(a: float, b: float, step: float):
    x = a
    while x <= b + 1e-12:
        yield round(x, 10)
        x += step


def harvest_curves() -> int:
    import win32com.client as client

    ksoft = client.Dispatch("KISSsoftCOM.KISSsoft")
    try:
        ksoft.SetSilentMode(True)
        ksoft.GetModule("M050", True)
        # q(n/t)：轴卡基座，t 由 d1/d2 派生=1，扫 n（即 n/t）；
        # 域外拒绝重算保持旧值——从 0.8 起扫、头部平台剔除
        _open(ksoft, KS_EXAMPLE / _BASES["shaft"])
        q_dense: dict[float, float] = {}
        for n in _frange(0.8, 4.0, 0.001):
            ksoft.SetVar("m050.n", f"{n:g}")
            ksoft.CallFunc("SizeLoadFactor")
            q_dense[n] = float(ksoft.GetVar("m050.q"))
        # psi(d1)：轴卡基座扫 d1，域 [5,80]（d1≥80 饱和 0.255）
        _open(ksoft, KS_EXAMPLE / _BASES["shaft"])
        psi_dense: dict[float, float] = {}
        for d1 in _frange(5.0, 80.0, 0.1):
            ksoft.SetVar("m050.d1", f"{d1:g}")
            ksoft.CallFunc("SizeDishingAngle")
            psi_dense[d1] = float(ksoft.GetVar("m050.psi"))
    finally:
        try:
            ksoft.ReleaseModule()
        except Exception:
            pass  # noqa: S110

    # 抽稀到内嵌网格（q：每 2 个稠密点取 1 → 0.002 步）
    q_lo, q_hi, q_step = Q_GRID
    q_xs = [round(q_lo + i * q_step, 10)
            for i in range(int(round((q_hi - q_lo) / q_step)) + 1)]
    q_rows = [[x, q_dense[x]] for x in q_xs]
    p_lo, p_hi, p_step = PSI_GRID
    p_xs = [round(p_lo + i * p_step, 10)
            for i in range(int(round((p_hi - p_lo) / p_step)) + 1)]
    psi_rows = [[x, psi_dense[x]] for x in p_xs]

    # 自证：端点锚值（COM 实证常数）
    assert math.isclose(q_rows[0][1], 5.386422013222292, rel_tol=1e-12), q_rows[0]
    assert math.isclose(q_rows[-1][1], 1.0318655203481317, rel_tol=1e-12), q_rows[-1]
    assert math.isclose(psi_rows[-1][1], 0.255, rel_tol=1e-15), psi_rows[-1]

    SEED_DIR.mkdir(parents=True, exist_ok=True)
    (SEED_DIR / "q_curve.json").write_text(json.dumps({
        "source": "KISSsoft 2026 M050 CallFunc('SizeLoadFactor') 稠密收割 "
                  "（0.001 步）抽稀 0.002 网格，2026-10-21",
        "x_name": "n/t", "y_name": "q", "rows": q_rows,
    }, ensure_ascii=False, indent=0), encoding="utf-8")
    (SEED_DIR / "psi_curve.json").write_text(json.dumps({
        "source": "KISSsoft 2026 M050 CallFunc('SizeDishingAngle') 收割 "
                  "（0.1 步原网格），psi 单位 rad，2026-10-21",
        "x_name": "d1 [mm]", "y_name": "psi [rad]", "rows": psi_rows,
    }, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"曲线落盘：{SEED_DIR}（q {len(q_rows)} 点 / psi {len(psi_rows)} 点）")
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in ("golden", "curves"):
        print(__doc__)
        print("用法：python gen_retaining_ring_m50_kisssoft.py golden|curves")
        return 2
    return harvest_golden() if sys.argv[1] == "golden" else harvest_curves()


if __name__ == "__main__":
    sys.exit(main())
