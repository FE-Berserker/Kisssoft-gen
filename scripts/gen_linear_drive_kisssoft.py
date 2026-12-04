"""LinearDrive（KISSsoft K015 直线驱动 / 梯形丝杠）金样收割器。

幂等重跑：官方算例 07 Linear Drive + 文件变体（UTF-16 ``key=value¶`` 行尾、
锚定行首正则替换、绝对路径 LoadFile）→ ``CalculateRetVal`` 唯一判据 →
``GetVar`` 全变量收割；全部案通过健全性过滤后一次性写
``tests/golden/linear_drive/kisssoft_k15.json``（失败不覆盖旧档）。

COM 形态照 ``gen_clamp_connection_kisssoft.py``：SetSilentMode →
GetModule("K015", True)（返回值丢弃、方法全在根对象）→ LoadFile 绝对路径 →
CalculateRetVal → GetVar → finally ReleaseModule。公式链口径见
pyffalo ``docs/specs/linear-drive-k15.md``「背景口径」。

反直觉发现（详见 spec）：
- 表行（DIN 103 / GB/T 5796 同值）六键 d/P/d2/D4/d3/D1 成套覆写才命中，
  单改 d/P 判废；H1 = (d−D1)/2 全模式统一（表行退化为 P/2）。
- L1 ≤ 2.5·d 为硬判废门（等值合规，超 1mm 即 False）。
- λ < 20 短螺杆分支：除 TScrew/Sigmadz/A3min=Fa/σdzul/Lk/λ/Wp 外，
  压杆块与 p/pzul/η/τt/σv/全部安全系数清零（η 也置 0）。
- Tflag 给定转矩时轴向力反推：Fa = 2T/d2·tan(φ∓ρ)；d3min 定径用
  unscrew 侧轴向力。
- etaUnscrew ≡ etaScrew（内核惰性别名）；Vst（滑动速度）随 Nstart 符号
  翻转、own 模式 Nstart 不消费——内核公式不自洽，金样只作回显见证，
  不进断言（pyffalo 用标准运动学公式，记口径差）。
- own 几何模式 phiScrew 回显是陈旧残影，实际 φ = atan(Ph/(π·d2)) 重算。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pyffalo_root

ROOT = pyffalo_root.repo_root()
sys.path.insert(0, str(ROOT / "src"))

KS_EXAMPLE = Path(r"C:\KISSsoft 2026\example")
KS_DAT = Path(r"C:\KISSsoft 2026\dat\K015-001.DAT")
CASES_DIR = ROOT / "tmp" / "k15_harvest_cases"
GOLDEN = ROOT / "tests" / "golden" / "linear_drive" / "kisssoft_k15.json"

#: 官方算例基座
_BASES = {
    "ex07": "07 Linear Drive.K15",
}


def _thread_rows() -> dict[tuple[float, float], tuple[float, ...]]:
    """K015-001.DAT 行表 (d,P) -> (d, P, d2, D4, d3, D1)。"""
    rows: dict[tuple[float, float], tuple[float, ...]] = {}
    for ln in KS_DAT.read_bytes().decode("cp1252").replace("\r\n", "\n").split("\n"):
        if ln.startswith("#") or "|" not in ln:
            continue
        parts = ln.split("|")
        if len(parts) == 6:
            r = tuple(float(p) for p in parts)
            rows.setdefault((r[0], r[1]), r)
    return rows


_ROWS = _thread_rows()


def _row_changes(d: float, p: float, l1: float | None = None
                 ) -> list[tuple[str, object]]:
    r = _ROWS[(d, p)]
    ch = [("k15.d", f"{r[0]:g}"), ("k15.P", f"{r[1]:g}"), ("k15.d2", f"{r[2]:g}"),
          ("k15.D4", f"{r[3]:g}"), ("k15.d3", f"{r[4]:g}"), ("k15.D1", f"{r[5]:g}")]
    if l1 is not None:
        ch.append(("k15.L1", l1))
    return ch


#: 案集（name, base, changes）——覆盖矩阵：摩擦角 / 载荷类型三档 / 受载构型
#: （压力机/闸阀）/ 丝杠材料三档（E295/E335/S235）/ 长细比全域（λ<20 短螺杆、
#: Tetmajer、Johnson、λ≥89 欧拉）/ Fa / 头数 / 螺纹行（表值与 GB/T 5796 同源）/
#: own 几何 / 螺母材料 / 许用系数 / 转矩给定模式 / 组合。
CASES: list[tuple[str, str, list[tuple[str, object]]]] = [
    ("base", "ex07", []),
    # 摩擦角（效率/转矩/自锁）
    ("rho_4", "ex07", [("k15.rho", 4)]),
    ("rho_5", "ex07", [("k15.rho", 5)]),
    ("rho_7", "ex07", [("k15.rho", 7)]),
    ("rho_8", "ex07", [("k15.rho", 8)]),
    ("rho_10", "ex07", [("k15.rho", 10)]),
    ("rho_12", "ex07", [("k15.rho", 12)]),
    # 受载构型（0=压力机 fall=0 SiS=0；1=闸阀 SiS=σdzul/σv）
    ("fall_1", "ex07", [("k15.fall", 1)]),
    # 载荷类型（0 静载 / 1 交变 / 2 脉动）
    ("belast_1", "ex07", [("k15.belast", 1)]),
    ("belast_2", "ex07", [("k15.belast", 2)]),
    ("fall1_belast1", "ex07", [("k15.fall", 1), ("k15.belast", 1)]),
    # 丝杠材料（0=E295 / 1=E335 / 2=S235：λ0、Tetmajer 线、强度值全套联动）
    ("spindel_1", "ex07", [("k15.spindel", 1)]),
    ("spindel_2", "ex07", [("k15.spindel", 2)]),
    ("sp1_rho10_fall1", "ex07", [("k15.spindel", 1), ("k15.rho", 10),
                                 ("k15.fall", 1)]),
    ("sp2_belast2", "ex07", [("k15.spindel", 2), ("k15.belast", 2)]),
    ("sp2_L2000", "ex07", [("k15.spindel", 2), ("k15.L", 2000)]),
    # 长细比全域：λ<20 短螺杆 / Tetmajer / 边界 / 欧拉
    ("L_100", "ex07", [("k15.L", 100)]),
    ("L_357", "ex07", [("k15.L", 357)]),
    ("L_400", "ex07", [("k15.L", 400)]),
    ("L_1000", "ex07", [("k15.L", 1000)]),
    ("L_1589", "ex07", [("k15.L", 1589)]),
    ("L_1590", "ex07", [("k15.L", 1590)]),
    ("L_2000", "ex07", [("k15.L", 2000)]),
    ("L_3000", "ex07", [("k15.L", 3000)]),
    # 螺母长度（2.5d 硬门边界：150 合规）
    ("L1_60", "ex07", [("k15.L1", 60)]),
    ("L1_90", "ex07", [("k15.L1", 90)]),
    ("L1_150", "ex07", [("k15.L1", 150)]),
    # 轴向力
    ("Fa_50k", "ex07", [("k15.Fa", 50000)]),
    ("Fa_200k", "ex07", [("k15.Fa", 200000)]),
    # 头数（导程角 / Vst 符号翻转见证）
    ("Nstart_1", "ex07", [("k15.Nstart", 1)]),
    ("Nstart_2", "ex07", [("k15.Nstart", 2)]),
    ("Nstart_4", "ex07", [("k15.Nstart", 4)]),
    ("Nstart_5", "ex07", [("k15.Nstart", 5)]),
    ("Nstart_8", "ex07", [("k15.Nstart", 8)]),
    # 螺纹行（GB/T 5796 同值；L1 压到 1.5d 合规）
    ("tr_20x2", "ex07", _row_changes(20, 2, 30)),
    ("tr_30x3", "ex07", _row_changes(30, 3, 45)),
    ("tr_40x7", "ex07", _row_changes(40, 7, 60)),
    ("tr_55x3", "ex07", _row_changes(55, 3, 82)),
    ("tr_70x10", "ex07", _row_changes(70, 10, 105)),
    ("tr_85x4", "ex07", _row_changes(85, 4, 127)),
    ("tr_100x4", "ex07", _row_changes(100, 4, 150)),
    ("tr_120x6", "ex07", _row_changes(120, 6, 180)),
    ("tr_150x6", "ex07", _row_changes(150, 6, 225)),
    ("tr_60x14", "ex07", _row_changes(60, 14, 130)),
    # own 几何（K015NORMID=19999：H1=(d−D1)/2、φ 按新 d2 重算）
    ("own_d3_52", "ex07", [("k15.K015NORMID", 19999), ("k15.d2", 56),
                            ("k15.D4", 62), ("k15.d3", 52), ("k15.D1", 53)]),
    ("own_D1_54", "ex07", [("k15.K015NORMID", 19999), ("k15.D1", 54)]),
    # 螺母材料（pyffalo Basic 同源：C45(2) Rm=700 / C60 Rm=850 / C45(1) Rm=700）
    ("nut_c60", "ex07", [("k15.matm.DBID", 10030)]),
    ("nut_c45_1", "ex07", [("k15.matm.DBID", 10010)]),
    # 许用面压系数与安全系数档
    ("faktpzul_009", "ex07", [("k15.faktpzul", 0.009)]),
    ("SollSierf_6", "ex07", [("k15.SollSierf", 6)]),
    ("SollSid_6", "ex07", [("k15.SollSid", 6)]),
    # 转矩给定模式（Fa 由 T 反推：拧紧/退扣两侧分离；d3min 用退扣侧）
    ("Tflag_50k", "ex07", [("k15.Tflag", True), ("k15.T", 50000)]),
    ("Tflag_800k", "ex07", [("k15.Tflag", True), ("k15.T", 800000)]),
    # 组合（行 × 载荷 / 行 × 构型 × 摩擦 × 头数）
    ("tr70_belast1", "ex07", _row_changes(70, 10, 105) + [("k15.belast", 1)]),
    ("tr40_fall1_rho8", "ex07", _row_changes(40, 7, 60)
     + [("k15.fall", 1), ("k15.rho", 8), ("k15.Nstart", 2)]),
]

#: 收割变量名录（RPT K015la0.RPT 花括号集 + 输入回显 + d3min/A3min 派生）
VARS = [
    "k15.d", "k15.P", "k15.d2", "k15.D4", "k15.d3", "k15.D1", "k15.H1",
    "k15.Nstart", "k15.L", "k15.L1", "k15.Lk", "k15.Fa", "k15.FaScrew",
    "k15.FaUnscrew", "k15.T", "k15.Tflag", "k15.TScrew", "k15.TUnscrew",
    "k15.speed", "k15.rho", "k15.phiScrew", "k15.phiUnscrew",
    "k15.phiCalcScrew", "k15.phiCalcUnscrew", "k15.etaScrew", "k15.etaUnscrew",
    "k15.Vst",
    "k15.spindel", "k15.belast", "k15.fall", "k15.K015NORMID",
    "k15.matm.DBID", "k15.matm.bez",
    "k15.E", "k15.Rp02", "k15.SigmazdSch", "k15.SigmazdW", "k15.TautF",
    "k15.Tautsch", "k15.TautW", "k15.Lambdanull",
    "k15.faktpzul", "k15.SollSid", "k15.SollSitau", "k15.SollSisigd",
    "k15.SollSipm", "k15.SollSierf",
    "k15.Wp", "k15.Lambda", "k15.LambdanullJoh", "k15.SigmaK", "k15.SigmaKJ",
    "k15.SigmadS", "k15.SigmadP", "k15.Sigmadzzul", "k15.Tautzul",
    "k15.SigmadzScrew", "k15.SigmadzUnscrew", "k15.TautScrew", "k15.TautUnscrew",
    "k15.SigmavScrew", "k15.SigmavUnscrew", "k15.SigmavorhScrew",
    "k15.SigmavorhUnscrew",
    "k15.pScrew", "k15.pUnscrew", "k15.pzul",
    "k15.SiSScrew", "k15.SiSUnscrew", "k15.SiSScrewKnick", "k15.SiSUnscrewKnick",
    "k15.SiSScrewKnickJ", "k15.SiSUnscrewKnickJ", "k15.SiSd",
    "k15.SiSigmaScrew", "k15.SiSigmaUnscrew", "k15.SiTauScrew", "k15.SiTauUnscrew",
    "k15.SiSpScrew", "k15.SiSpUnscrew", "k15.d3min", "k15.A3min",
    "k15.PCalcScrew", "k15.PCalcUnscrew",
]

#: λ≥20 案的非空结果键（λ<20 案压杆/面压链合法清零）
_RESULT_KEYS_LONG = ("k15.TScrew", "k15.TUnscrew", "k15.etaScrew",
                     "k15.SigmaK", "k15.SiSigmaScrew", "k15.SiTauScrew",
                     "k15.SiSpScrew", "k15.SiSScrewKnick", "k15.d3min")
_RESULT_KEYS_SHORT = ("k15.TScrew", "k15.SigmadzScrew", "k15.A3min")


def _setkey(text: str, key: str, val) -> str:
    """锚定行首替换（[^¶\\r\\n]* 不跨行，K14 轮教训）。"""
    text, n = re.subn(rf"^{re.escape(key)}=[^¶\r\n]*¶", f"{key}={val}¶",
                      text, flags=re.MULTILINE)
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
    s = str(raw).rstrip("\u00b6").strip()
    try:
        return float(s)
    except ValueError:
        return s


def main() -> int:
    import win32com.client as client

    texts = {n: (KS_EXAMPLE / f).read_text("utf-16")
             for n, f in _BASES.items()}
    CASES_DIR.mkdir(parents=True, exist_ok=True)
    ksoft = client.Dispatch("KISSsoftCOM.KISSsoft")
    cases: dict[str, dict] = {}
    try:
        ksoft.SetSilentMode(True)
        ksoft.GetModule("K015", True)
        for idx, (name, base, changes) in enumerate(CASES, start=1):
            t = texts[base]
            for key, val in changes:
                t = _setkey(t, key, val)
            case = CASES_DIR / f"k15_{idx:03d}_{name}.K15"
            case.write_text(t, "utf-16")
            ksoft.LoadFile(str(case))
            ok = ksoft.CalculateRetVal()
            if not ok:
                raise SystemExit(f"[{name}] CalculateRetVal=False（金样案须全部可算）")
            expect = {v: _getvar(ksoft, v) for v in VARS}
            # 健全性：结果变量缺一即废（None 不允许进金样；0.0 合法清零）
            keys = (_RESULT_KEYS_LONG
                    if expect["k15.Lambda"] is not None
                    and expect["k15.Lambda"] >= 20 else _RESULT_KEYS_SHORT)
            for key in keys:
                if expect[key] is None:
                    raise SystemExit(f"[{name}] 结果变量 {key} 为空")
            cases[name] = {"file": _BASES[base], "changes":
                           [[k, v] for k, v in changes], "expect": expect}
            lam = expect["k15.Lambda"]
            print(f"[{idx:02d}/{len(CASES)}] {name}: λ={lam:.3f} "
                  f"TS={expect['k15.TScrew']:.6g} "
                  f"SiSK={expect['k15.SiSScrewKnick']:.6g}")
    finally:
        try:
            ksoft.ReleaseModule()
        except Exception:
            pass  # noqa: S110 —— 释放失败不带走收割结果
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps({
        "source": "KISSsoft 2026 K015 official example 07 Linear Drive + file "
                  "variants (COM GetVar, CalculateRetVal-gated), 2026-10-09",
        "note": "单位：几何 mm、力 N、转矩 N·m、应力 N/mm²、角度 °。"
                "螺纹行 d/P/d2/D4/d3/D1 六键成套覆写（GB/T 5796 与 DIN 103 同值）；"
                "H1=(d−D1)/2；L1≤2.5d 硬判废门；λ<20 短螺杆分支除 TScrew/Sigmadz/"
                "A3min=Fa/σdzul/Lk/λ/Wp 外压杆与面压与 η/τt/σv/安全系数全清零；"
                "Tetmajer：E295/E335 σK=335−0.62λ（λ0=89）、S235 310−1.14λ（λ0=105），"
                "λ≥λ0 欧拉 π²E/λ²；Johnson σKJ=Rp02(1−λ²/(5λ0J²))、λ0J=π√(E/Rp02)，"
                "λ≥λ0J 置 0；τtF=0.58·Rp02；belast 0/1/2=静/交变/脉动→"
                "σdzul∈{Rp02/1.5, σzdW/2, σzdSch/2}、τtzul 同构；"
                "Tflag：Fa=2T/d2·tan(φ∓ρ)、d3min=(64·FaUnscrew·SollSid·Lk²/π³E)^0.25；"
                "etaUnscrew≡etaScrew（内核别名）；Vst 内核公式不自洽"
                "（Nstart 符号翻转、own 模式 Nstart 不消费、d2/ρ 无关）——"
                "仅回显见证不进断言，pyffalo 用标准运动学滑动速度记口径差；"
                "own 几何模式 phiScrew 回显为陈旧残影，实际 φ=atan(Ph/(π·d2)) 重算；"
                "own 案 own_d3_52/own_D1_54 的 Vst 不作见证。"
                "spindel 0/1/2=E295/E335/S235（丝杠材料限定三档）。",
        "harvest": "python tools/gen_linear_drive_kisssoft.py",
        "cases": cases,
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"金样落盘：{GOLDEN}（{len(cases)} 案）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
