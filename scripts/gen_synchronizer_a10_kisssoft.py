"""A10 齿轮同步器（Gear Synchroniser）金样收割器。

官方算例 ``01 Gear Synchroniser.A10`` + 文件变体矩阵（UTF-16 ``key=value¶``
行尾、锚定行首替换、命中数 ≠ 1 即废）→ ``CalculateRetVal`` 判废标记 →
``GetVar`` 逐变量收割，全部案跑完后一次性写
``tests/golden/synchronizer/kisssoft_a10.json``（失败不覆盖旧档）。

公式链口径（COM 反推钉死，见 pyffalo ``docs/specs/synchronizer-a10.md``）
----------------------------------------------------------------------
输入钳位（内核在读档后静默改写，回显即钳后值）：

- ``alpha_min = atan(f1)``（锥自锁限）；``beta_max = atan(1/f2)``（C 楔面因子
  的极点）；``beta_min`` 由**阻挡条件**给出
  ``tan beta_min = (1 - L*f2)/(L + f2)``，``L = (f1/sin alpha_eff)*(Dco/Ds)``。

判废门（``CalculateRetVal`` False）：``F_S < C/2``（``C`` 为阻挡齿面最大力）。

结果闭式（``K_A`` 进 F_S）：

- ``kw = deltaN*2pi/60``；``F_S = Fm*i*eta*K_A``
- 同步时间 ``Ts = Isynch*kw*2000/(F_S*f1*Dco)``（用 ``Dco/2`` 作摩擦半径，
  与锥角无关——内核简化口径）
- 摩擦功率 ``P = F_S*f1*(Dco/2000)/sin(alpha_eff)*kw``
- 最大力 ``Fop = F_S + C``，
  ``C = 4*M_loss*1000/Ds*(sin b + f2 cos b)/(cos b - f2 sin b)``
- 温升 ``dT = K_dT*Isynch*kw^2*f2/(2*f1*sin(alpha_eff)*b*(Dco^2-Dci^2))``，
  内核常数 ``K_dT = 739.138247262953``
- 循环数 ``Nc = floor(50*pi*b*(Dco^2-Dci^2)*f1*sin(alpha_eff)/(Isynch*kw^2)
  * 10**(4-wearRate))``（导出变量为整数截断；K_N 标定 1e-6，内核在 Δn
  小档另有 ~1e-6 自不一致 —— 测试按 ±1 计数对账），
  ``SN = Nc/1000``；``noOfCone`` 线性放大许可循环数
- 自由行程 ``t1 = sqrt(2*s1*ms/(1000*F_S))``、
  ``t2 = sqrt(2*s2*ms/(1000*G))``，``G = 2*f2*M_loss*1000/Ds``
- 总时间 ``Ttot = Ts + t1 + t2 + R``，其中第三相 ``R``（齿顶 x 索引段）
  **未获闭式**：金样容差分档见 ``note``。

已知内核怪值
------------
- ``wearRate >= 8`` 越界回落（``Nc`` 恒为 base×5）——组件 Literal[0..7] 不建模；
- ``mu``（静摩擦）与 ``theta``（钢球阻挡角）在全部输出上惰性（见证案）。

用法::

    python gen_synchronizer_a10_kisssoft.py            # 出金样（幂等）
    python gen_synchronizer_a10_kisssoft.py --probe    # 只跑 base 并打印
"""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import pyffalo_root

ROOT = pyffalo_root.repo_root()
KS_EXAMPLE = Path(r"C:\KISSsoft 2026\example")
CASES_DIR = ROOT / "tmp" / "a10_harvest_cases"
GOLDEN = ROOT / "tests" / "golden" / "synchronizer" / "kisssoft_a10.json"

_BASE_NAME = "01 Gear Synchroniser.A10"
#: 官方算例基座（唯一 .A10 算例）
_BASES = {"ex01": _BASE_NAME}

VARS = [
    # 输入回显（含钳位后值）
    "a010.Dco", "a010.Dci", "a010.alpha", "a010.b", "a010.theta",
    "a010.Ds", "a010.beta", "a010.ms", "a010.x", "a010.noOfCone",
    "a010.Fm", "a010.i", "a010.eta", "a010.mu", "a010.f1", "a010.f2",
    "a010.KA", "a010.wearRate", "a010.Ig", "a010.Isynch", "a010.deltaN",
    "a010.MLoss", "a010.s1", "a010.s2",
    # 输出
    "a010.SN", "a010.NumCyclesActual", "a010.synchronisation",
    "a010.totalSynchTime", "a010.operForce", "a010.frictionPower",
    "a010.deltaTemp",
]

rad = lambda d: d * math.pi / 180.0

CASES: list[tuple[str, dict[str, object]]] = [
    # ---- 官方算例基座 ----
    ("ex01", {}),
    # ---- 几何单因子 ----
    ("geo_Dco_60", {"a010.Dco": 60.0}),
    ("geo_Dco_51", {"a010.Dco": 51.0}),
    ("geo_Dci_40", {"a010.Dci": 40.0}),
    ("geo_Dci_20", {"a010.Dci": 20.0}),
    ("geo_b_20", {"a010.b": 20.0}),
    ("geo_b_2", {"a010.b": 2.0}),
    ("geo_Ds_58", {"a010.Ds": 58.0}),
    ("geo_Ds_80", {"a010.Ds": 80.0}),
    ("geo_x_0p5", {"a010.x": 0.5}),
    ("geo_x_1p5", {"a010.x": 1.5}),
    ("geo_x_7", {"a010.x": 7.0}),
    ("geo_x_12", {"a010.x": 12.0}),
    ("geo_ms_0p5", {"a010.ms": 0.5}),
    ("geo_ms_4", {"a010.ms": 4.0}),
    # ---- 角度单因子（未触钳位）----
    ("ang_alpha_6", {"a010.alpha": rad(6.0)}),
    ("ang_alpha_7p5", {"a010.alpha": rad(7.5)}),
    ("ang_alpha_12", {"a010.alpha": rad(12.0)}),
    ("ang_beta_60", {"a010.beta": rad(60.0)}),
    ("ang_beta_70", {"a010.beta": rad(70.0)}),
    # ---- 输入钳位见证 ----
    ("clamp_alpha_4_lt_atan_f1", {"a010.alpha": rad(4.0)}),
    ("clamp_alpha_2", {"a010.alpha": rad(2.0)}),
    ("clamp_alpha_f1_0p2", {"a010.f1": 0.2}),
    ("clamp_alpha_f1_0p4", {"a010.f1": 0.4}),
    ("clamp_beta_30_lt_min", {"a010.beta": rad(30.0)}),
    ("clamp_beta_40", {"a010.beta": rad(40.0)}),
    ("clamp_beta_f1_0p02", {"a010.f1": 0.02, "a010.beta": rad(30.0)}),
    ("clamp_beta_f1_0p05", {"a010.f1": 0.05, "a010.beta": rad(30.0)}),
    ("clamp_beta_75_gt_max", {"a010.beta": rad(75.0)}),
    ("clamp_beta_80", {"a010.beta": rad(80.0)}),
    ("clamp_beta_f2_0p4", {"a010.f2": 0.4}),
    # ---- 摩擦 ----
    ("fri_f1_0p02", {"a010.f1": 0.02}),
    ("fri_f1_0p15", {"a010.f1": 0.15}),
    ("fri_f1_0p25", {"a010.f1": 0.25}),
    ("fri_f2_0p1", {"a010.f2": 0.1}),
    ("fri_f2_0p15", {"a010.f2": 0.15}),
    ("fri_f2_0p3", {"a010.f2": 0.3}),
    ("witness_mu_0p4", {"a010.mu": 0.4}),
    ("witness_theta_20", {"a010.theta": rad(20.0)}),
    ("witness_theta_80", {"a010.theta": rad(80.0)}),
    # ---- 工况 ----
    ("op_Fm_40", {"a010.Fm": 40.0}),
    ("op_Fm_150", {"a010.Fm": 150.0}),
    ("op_i_12", {"a010.i": 12.0}),
    ("op_eta_0p95", {"a010.eta": 0.95}),
    ("op_KA_2", {"a010.KA": 2.0}),
    ("op_KA_1p5", {"a010.KA": 1.5}),
    ("op_MLoss_0p15", {"a010.MLoss": 0.15}),
    ("op_MLoss_0p05", {"a010.MLoss": 0.05}),
    ("op_Ig_0p05", {"a010.Ig": 0.05}),
    ("op_Ig_0p001", {"a010.Ig": 0.001}),
    ("op_Isynch_0p02", {"a010.Isynch": 0.02}),
    ("op_Isynch_0p001", {"a010.Isynch": 0.001}),
    ("op_dn_100", {"a010.deltaN": 100.0}),
    ("op_dn_500", {"a010.deltaN": 500.0}),
    ("op_s1_30", {"a010.s1": 30.0}),
    ("op_s2_15", {"a010.s2": 15.0}),
    # ---- 判废门（F_S = C/2 两侧）----
    ("gate_Fm_16p3_below", {"a010.Fm": 16.3}),
    ("gate_Fm_16p39_above", {"a010.Fm": 16.39}),
    ("gate_ml015_Fm_8p19", {"a010.MLoss": 0.15, "a010.Fm": 8.19}),
    ("gate_ml015_Fm_8p2", {"a010.MLoss": 0.15, "a010.Fm": 8.2}),
    ("gate_MLoss_0p6", {"a010.MLoss": 0.6}),
    ("gate_eta_0p7", {"a010.eta": 0.7}),
    ("gate_i_4", {"a010.i": 4.0}),
    # ---- 磨损等级 ----
    ("wr_0", {"a010.wearRate": 0.0}),
    ("wr_1", {"a010.wearRate": 1.0}),
    ("wr_2", {"a010.wearRate": 2.0}),
    ("wr_3", {"a010.wearRate": 3.0}),
    ("wr_5", {"a010.wearRate": 5.0}),
    ("wr_6", {"a010.wearRate": 6.0}),
    ("wr_7", {"a010.wearRate": 7.0}),
    # ---- 锥数 ----
    ("cone_1", {"a010.noOfCone": 1.0}),
    ("cone_2", {"a010.noOfCone": 2.0}),
    # ---- 组合案 ----
    ("mix_f2_0p1_f1_0p05", {"a010.f2": 0.1, "a010.f1": 0.05}),
    ("mix_x7_beta_65", {"a010.x": 7.0, "a010.beta": rad(65.0)}),
    ("mix_Ig0p05_x7", {"a010.Ig": 0.05, "a010.x": 7.0}),
    ("mix_Ds58_x6", {"a010.Ds": 58.0, "a010.x": 6.0}),
    ("mix_MLoss0p1_Ig0p02", {"a010.MLoss": 0.1, "a010.Ig": 0.02}),
    ("mix_dn500_Is0p01", {"a010.deltaN": 500.0, "a010.Isynch": 0.01}),
    ("mix_b20_Dco60", {"a010.b": 20.0, "a010.Dco": 60.0}),
    ("mix_Fm60_x3p5", {"a010.Fm": 60.0, "a010.x": 3.5}),
]


def load_base_text(which: str = "ex01") -> str:
    raw = (KS_EXAMPLE / _BASES[which]).read_bytes()
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le")
    return raw.decode("utf-16")


def make_variant(text: str, changes: dict[str, object]) -> str:
    for key, val in changes.items():
        pat = re.compile(r"^%s=[^\u00b6\r\n]*" % re.escape(key), re.M)
        new = "%s=%r" % (key, val) if isinstance(val, float) else "%s=%s" % (key, val)
        text, n = pat.subn("%s=%s" % (key, val), text)
        if n != 1:
            raise SystemExit("变体锚定失败 %s：命中 %d（键名/格式漂移）" % (key, n))
    return text


def norm(v):
    """GetVar 归一化：异常/None/空串 → None；数值串 → float。"""
    if v is None:
        return None
    s = str(v).strip().rstrip("\u00b6")
    if s == "":
        return None
    try:
        return float(s)
    except ValueError:
        return s


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    probe = "--probe" in argv

    import win32com.client

    CASES_DIR.mkdir(parents=True, exist_ok=True)
    caselist = [CASES[0]] if probe else CASES
    ksoft = win32com.client.Dispatch("KISSsoftCOM.KISSsoft")
    out_cases: dict[str, dict] = {}
    ok_flag: dict[str, bool] = {}
    try:
        ksoft.SetSilentMode(True)
        ksoft.GetModule("A010", True)
        for base_key in ("ex01",):
            base_text = load_base_text(base_key)
            for name, changes in caselist:
                path = CASES_DIR / (name + ".A10")
                path.write_bytes(
                    b"\xff\xfe" + make_variant(base_text, changes).encode("utf-16-le"))
                ksoft.LoadFile(str(path))
                ret = bool(ksoft.CalculateRetVal())
                expect = {}
                for v in VARS:
                    val = norm(ksoft.GetVar(v))
                    if val is not None:
                        expect[v] = val
                out_cases[name] = {
                    "file": _BASES[base_key],
                    "changes": [[k, v] for k, v in changes.items()],
                    "retval": ret,
                    "expect": expect,
                }
                ok_flag[name] = ret
                ttot = expect.get("a010.totalSynchTime")
                print("%-24s retval=%-6s SN=%-9s Ts=%-12s Ttot=%-12s Fop=%s" % (
                    name, ret, expect.get("a010.SN"),
                    expect.get("a010.synchronisation"), ttot,
                    expect.get("a010.operForce")), flush=True)
    finally:
        try:
            ksoft.ReleaseModule()
        except Exception:
            pass

    if probe:
        print("probe 完成：1 案，未写金样")
        return 0

    n_ok = sum(1 for v in ok_flag.values() if v)
    payload = {
        "source": "KISSsoft 2026 A010 official example %s + file variants "
                  "(COM GetVar, CalculateRetVal-gated), 2026-10-09" % _BASE_NAME,
        "note": (
            "单位：几何 mm / kg，角度存档为 rad（报告按 deg 显示）、力 N、扭矩 "
            "M_loss N·m、惯量 kg·m²、转速差 1/min。"
            "输入钳位（内核装档后静默改写，回显即钳后值）：alpha_eff = max(alpha, "
            "atan(f1))；beta_eff = clamp(beta, beta_min, atan(1/f2))，beta_min 由阻挡"
            "条件给出 tan(beta_min) = (1 - L*f2)/(L + f2)，L = (f1/sin alpha_eff)*"
            "(Dco/Ds)。判废门：retval=false 的案 = F_S < C/2（F_S = Fm*i*eta*KA，C 为"
            "阻挡齿面最大力）；此类案部分输出为内核陈旧值/0，测试只断言算例标记与"
            "可复现量。闭式（K_A 进 F_S）：kw = deltaN*2pi/60；Ts = Isynch*kw*2000/"
            "(F_S*f1*Dco)；P = F_S*f1*(Dco/2000)/sin(alpha_eff)*kw；Fop = F_S + C，"
            "C = 4*M_loss*1000/Ds*(sin b + f2 cos b)/(cos b - f2 sin b)（b = beta_eff）；"
            "dT = K_dT*Isynch*kw^2*f2/(2*f1*sin(alpha_eff)*b_geo*(Dco^2-Dci^2))，内核"
            "常数 K_dT = 739.138247262953（315 案逐位）；Nc = floor(V*f1*sin(alpha_eff)"
            "*10^(4-wr)/(Isynch*kw^2)*K_N)，K_N = 199.9997352（名义 200，实测低 "
            "~1.3e-6；导出量为整数截断——金样按 ±1 计数对账，内核在 Δn 小档另有 "
            "~1e-6 自不一致），noOfCone 线性放大；SN = Nc/1000；t1 = sqrt(2*s1*ms/(1000*F_S))，"
            "t2 = sqrt(2*s2*ms/(1000*G))，G = 2*f2*M_loss*1000/Ds；Ttot = Ts + t1 + t2 + R，"
            "第三相 R（齿顶索引段）**未获闭式**：仓内组件用经验代理式，Ttot 容差分档 "
            "rtol 6e-2（实测 p95 1.7% / max 5.0%，见 docs/specs/synchronizer-a10.md）。"
            "已知内核怪值：wearRate >= 8 越界回落（Nc 恒 base*5，不入组件域）；mu 与 theta "
            "在全部输出上惰性（见证案 witness_mu_0p4 / witness_theta_20 / witness_theta_80）。"
        ),
        "harvest": "python scripts/gen_synchronizer_a10_kisssoft.py"
                   "（~/.zcode/skills/kisssoft-golden，输出写回 pyffalo "
                   "tests/golden/synchronizer/kisssoft_a10.json）",
        "cases": out_cases,
    }
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps(payload, indent=1, ensure_ascii=False),
                      encoding="utf-8")
    print("金样写出 %s（%d 案，%d 有效）" % (GOLDEN, len(out_cases), n_ok))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
