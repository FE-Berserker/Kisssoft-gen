"""KISSsoft Z011 单圆柱齿轮官方算例金样收割（COM GetVar 全精度 + 英文公制报告解析）。

pyffalo 侧消费方：`SingleGear`（components/gear/single_gear.py）。
落点：`tests/golden/single_gear/kisssoft_z11.json`（此前只有手抄报告值散落在
tests/unit/test_single_gear.py，3~4 位有效数字；本收割器把 KISSsoft 锚点升级为实机
全精度金样，官方 25 案全收）。

两路取值 + 一遍自动选 k 复核（每遍一个 COM 会话，先 CalculateRetVal 再读）：
1. GetVar 全精度（~20 位）——INPUT_KEYS / RESULT_KEYS；带公差的量按三态分别取
   `key.nul`（公称）/ `key.E`（最大实体侧）/ `key.i`（最小实体侧），`.m` 恒 0 不取。
2. 报告解析——`rpt/Z011Le0.RPT`（英文公制；模板后缀 = 语言，a=英文英寸且硬编码英寸换算，
   勿用）经 `ReportWithParameters(tpl, out, 0, 0)`（type 0 = RTF 带数据）出 RTF，
   rtf2text 转文本后逐行取 `[symbol]` 行。GetVar 不回吐的 report-only 量只有这条路：
   ha / hf / a0 / sc / ρmin / ξFa / ξFf / pt / pbt / DM 理论值 / βb——报告只给 3 位小数（mm）。
   报告表头带「修改人 / 修改日期 / 修改时间」时间戳：解析从「2 Tooth geometry」节起，
   表头不入档（幂等、与机器用户名无关）。
3. 自动选跨齿数复核（``auto_k``）——第二遍把变体文件的 ``ZR[0].KM.k`` 置 0 重算，只取
   KM 族结果。文件保存的 KM.k 是有效值时 KISSsoft 原样沿用（人工 / 历史指定），只有
   KM.k=0（或 99）触发自动选 k；官方算例里 08a 存 11、自动选 13，其余两值相同。

COM 机制坑（references/com-mechanics.md）：
- SetSilentMode 先行；GetModule('Z011', True) 返回值丢弃、全部方法在根对象调用；
- 无效模块名会毒化整个 COM 会话 → 每案独立 Dispatch；CalculateRetVal 唯一判据；
- `ReportWithParameters(…, 20)`（TXT Unicode）回的是**未展开的原始模板**
  （`<EXECUTE=…>` 指令原样留着），拿不到正文——必须走 type 0 的 RTF 再转文本；
- GetVarAsJson 对 Z011 也是 not_found（与其它模块一致），不可用。

Z011 变量名录（文件 = UTF-16 `key=value¶` 行，3208 行/案）：
- 输入：`ZS.Geo.{mn,alfn[rad],beta[rad]}`；`ZR[0].{z(内齿为负),x.nul,b,di,Schrage(手别),
  Vqual,As/Ada/Adf(公差三元组),KM.{k,DMeff},Tool.RefProfile.*,Tool.Hob.*,Tool.PinionCutter.*,
  Corr.*,mat.*}`；`RechSt.*`。
- 结果可达键见 RESULT_KEYS（`ZR[0].KM.*` 一族是测量值；`ZR[0].Tol.*` 是 ISO 1328 公差；
  `ZR[0].l_FaFf.nul` = 渐开线长度；`ZR[0].H` = 齿高；`ZR[0].KM.ha` = 弦齿高 hac）。
- 不可达（GetVar 空串，各命名空间与 .nul 后缀都试过）：ha / hf / a0 / sc / Linv /
  KsiFa / KsiFf / pt / pbt / rho_min / DM / pz / betab → 走报告。

用法：``python scripts/gen_single_gear_kisssoft.py``（本机 KISSsoft 2026 + 空闲席位；
每案约 25 s，两遍）。算废的案（CalculateRetVal=False，如依赖外部 DXF / 未支持的工艺）记
``"calc": false`` 且不存任何变量；REQUIRED 案算废才算收割失败。
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path

import rtf2text

import pyffalo_root

REPO = pyffalo_root.repo_root()
GOLDEN = REPO / "tests/golden/single_gear/kisssoft_z11.json"
KS_EX = Path("C:/KISSsoft 2026/example")
KS_RPT = Path("C:/KISSsoft 2026/rpt")
MODULE = "Z011"
REPORT_TEMPLATE = KS_RPT / "Z011Le0.RPT"

#: 官方算例目录全收（按文件名排序，幂等）；键 = 文件名 slug。
REQUIRED = ("01_spur", "03_helical_form_grinding", "09_inner_gear_with_shaper")

#: 锚键：算例确实载入的判据（空模块回吐 None）
ANCHOR = "ZR[0].d"

_R0 = "ZR[0]."


def _triplet(key: str) -> list[str]:
    """公差量的三态键。"""
    return [f"{key}.{s}" for s in ("nul", "E", "i")]


INPUT_KEYS = [
    "ZS.Geo.mn", "ZS.Geo.alfn", "ZS.Geo.beta",
    _R0 + "z", _R0 + "x.nul", _R0 + "b", _R0 + "di", _R0 + "dRing", _R0 + "kXmn",
    _R0 + "Schrage", _R0 + "PfeilNutB", _R0 + "Faseb", _R0 + "AngleFaseb",
    _R0 + "Vqual", _R0 + "VRqual", _R0 + "Rqual", _R0 + "Qpre",
    _R0 + "ZDTolID", _R0 + "ZADDTolID", _R0 + "ZDTolName", _R0 + "AdaTolName",
    *_triplet(_R0 + "As"), *_triplet(_R0 + "Ada"), *_triplet(_R0 + "Adf"),
    _R0 + "KM.k", _R0 + "KM.DMeff", _R0 + "KM.DMeffList",
]
for _tool in ("RefProfile", "Hob", "HobSP", "HobLeft", "Involute", "PinionCutter"):
    INPUT_KEYS += [
        _R0 + f"Tool.{_tool}." + k
        for k in ("DBID", "name", "mn", "alf_n", "beta", "z", "z0", "x0", "topping", "haP",
                  "haP0", "hfP", "hfP0", "rhofP", "rhofP0", "rhoaP", "rhoaP0", "hprP",
                  "hprP0", "alf_prP", "alf_prP0", "hFfP", "hFfP0", "hFaP", "alf_KP",
                  "alf_KP0", "input", "inputFM")
    ]
INPUT_KEYS += [
    _R0 + "Tool.type", _R0 + "Tool.finishing", _R0 + "Tool.q", _R0 + "Tool.pr",
    _R0 + "Tool.qTol", _R0 + "Tool.TsnV",
    *_triplet(_R0 + "Tool.PinionCutter.a0"),
    *_triplet(_R0 + "Tool.PinionCutter.dFa0"),
    *_triplet(_R0 + "Tool.PinionCutter.dFf0"),
    _R0 + "mat.DBID", _R0 + "mat.bez", _R0 + "mat.rho", _R0 + "mat.E", _R0 + "mat.Rm",
    _R0 + "mat.Rp", _R0 + "mat.ny", _R0 + "mat.limf", _R0 + "mat.limh", _R0 + "mat.isoclass",
    "RechSt.TolWahl", "RechSt.TolISO1328v1995", "RechSt.TolDIN3962", "RechSt.GeometrieMeth",
    "RechSt.ZahnZNachK", "RechSt.UseISO15144_my",
    _R0 + "Corr.verfahren", _R0 + "Corr.input", _R0 + "Corr.hFfP_xe", _R0 + "Corr.rhofP",
    _R0 + "Corr.hfP", _R0 + "Corr.startRoot", _R0 + "Corr.formHeight_asInput",
    _R0 + "Grinding.wormNbOfThreads", _R0 + "Grinding.nbOfPasses", _R0 + "Grinding.speed",
    _R0 + "KopfKant", _R0 + "Fased", _R0 + "AngleFased",
]

RESULT_KEYS = [
    _R0 + "d", _R0 + "dB", _R0 + "zn", _R0 + "px", _R0 + "Schn.pz", _R0 + "H",
    _R0 + "l_FaFf.nul", _R0 + "BP_f.sn", _R0 + "UnderCut", _R0 + "ISOGeo",
    "ZR[0].GeoSP.mt", "ZR[0].GeoSP.alft",
    *[_R0 + k + "." + s for k in ("da", "df", "x", "san", "sFan", "efn", "dFa", "dNa",
                                   "dNf0", "dNf", "zn", "px")
      for s in ("nul", "E", "i")],
    *[_R0 + "KM." + k + "." + s for k in ("sn", "ha", "k", "Wk", "MdK", "MrK", "MdR", "Md3R")
      for s in ("nul", "E", "i")],
    _R0 + "KM.dMWk", _R0 + "KM.dMMr",
    *[_R0 + k + "." + s for k in ("Mass", "TraeghMom") for s in ("nul", "E", "i")],
    *[_R0 + "Tol." + k for k in (
        "fp", "fpe", "Fpz8", "Fp", "fu", "ff", "fHa", "Ff", "ffb", "fHb", "Fb", "Fr",
        "Fi1", "fi1", "Fi2", "fi2", "FidT2", "fidT2", "VpA", "VphiT", "VpsiT", "VrT",
        "VcqT", "VqT", "FidT", "fidT", "Rs")],
]

HARVEST = "python scripts/gen_single_gear_kisssoft.py"

SOURCE = (
    "KISSsoft 2026 Z011 单圆柱齿轮官方算例全收（C:/KISSsoft 2026/example/*.Z11），"
    "COM GetVar 全精度（输入 + 结果三态 nul/E/i）+ 英文公制报告 Z011Le0.RPT 解析"
    "（report-only 量，3 位小数）。收割日 2026-11-26。"
)

NOTE = (
    "一案一个 COM 会话：Dispatch → SetSilentMode → GetModule('Z011', True) → LoadFile → "
    "CalculateRetVal → GetVar → ReportWithParameters(Z011Le0.RPT, type 0 RTF) → ReleaseModule。\n"
    "inputs = GetVar 回读的算例输入（与文件存档值一致，全精度）；results = GetVar 全精度结果；"
    "report.rows = 报告 [symbol] 行（vals 为报告打印串，mm 3 位小数；重复符号追加 #2/#3），"
    "report.notes = 无符号文本行（公差标准 / 齿厚公差代号等）。\n"
    "三态：.nul 公称；.E / .i = 计入全部公差后的最大 / 最小实体侧（KISSsoft .e/.i）；"
    "pyffalo 侧对应 *_e / *_i 输出（外齿 da：_e=最大，_i=最小；内齿方向相反，以数值为准）。\n"
    "齿数符号：KISSsoft 内齿 z 与 x.nul 均为负；pyffalo SingleGear 用正 Z / 正 x + "
    "GearType='Internal'。\n"
    "report-only（GetVar 不回吐）：ha hf a0 sc ρmin ξFa ξFf pt pbt DM βb。\n"
    "ha/hf/pt/pbt/βb/sc/DM 均有闭式（见 SingleGear），报告值只作 3 位小数交叉核对。\n"
    "质量 / 转动惯量按 KISSsoft 近似式「(da+df)/2…di 圆环」（不计精确齿形），"
    "pyffalo Solid3D 质量属性与之口径不同，仅同口径时可比。\n"
    "算案件 \"calc\": false = CalculateRetVal=False（依赖外部文件或本机无相应工艺许可），"
    "不存任何变量，不是金样缺口。\n"
    "auto_k = 第二遍把 ZR[0].KM.k 置 0 触发 KISSsoft 自动选跨齿数后的 KM 族结果：文件保存的 "
    "KM.k 是有效值时被沿用、不触发重选（08a 存 11、自动选 13），pyffalo 的 k 规则对账以 "
    "auto_k 为准。"
)


def _slug(name: str) -> str:
    s = re.sub(r"[^0-9a-zA-Z]+", "_", name).strip("_").lower()
    return s


def _gv(ks, name: str):
    try:
        raw = ks.GetVar(name)
    except Exception:  # noqa: BLE001
        return None
    if raw is None:
        return None
    s = str(raw).rstrip("\u00b6").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        if s.lower() == "true":
            return True
        if s.lower() == "false":
            return False
        return s


_SYM = re.compile(r"^\[[^\[\]]+\]$")
_SEC = re.compile(r"^(\d+(?:\.\d+)*)\s+(\S.*)$")
_UNITS = {"(mm)", "(µm)", "(°)", "(g)", "(in)", "(kg*m²)", "(%)"}


def parse_report(text: str) -> dict:
    """报告文本 → {"rows": {symbol: row}, "notes": [[label, text], ...]}。

    行形如 ``Label\\t[symbol]\\t   value`` / ``Label\\t[symbol]\\t  v1 /\\tv2`` /
    ``\\t[symbol]\\t value``（续行沿用上一行 label）。从「2 …」节起解析，表头
    （含修改人 / 修改时间时间戳）与尾注「最终报告 (行: N)」不入档。
    """
    rows: dict[str, dict] = {}
    notes: list[list[str]] = []
    sec = ""
    last_label = ""
    started = False
    for raw in text.split("\n"):
        s = raw.strip()
        if not started:
            if s.startswith("2 ") and _SEC.match(s):
                started = True
            continue
        if not s or s.startswith("最终报告") or s.startswith("KISSsoft Release"):
            continue
        parts = [p.strip() for p in raw.split("\t")]
        parts = [p for p in parts if p]
        if not parts:
            continue
        if set(parts[0]) <= set("- "):  # 装饰分隔线
            continue
        if len(parts) == 1 and _SEC.match(parts[0]):
            sec = parts[0]
            continue
        sym = None
        idx = -1
        for i, p in enumerate(parts):
            if _SYM.match(p):
                sym, idx = p[1:-1], i
                break
        if sym is None:
            if len(parts) == 1:
                notes.append(["", parts[0]])
            elif len(parts) == 2:
                notes.append([parts[0], parts[1]])
            else:
                notes.append([" ".join(parts[:-1]), parts[-1]])
            continue
        label_parts = parts[:idx]
        unit = ""
        label = " ".join(label_parts)
        for u in _UNITS:
            if label.endswith(u):
                unit = u
                label = label[: -len(u)].strip()
        if not label or label in _UNITS:
            label = last_label
        last_label = label
        vals = [p.rstrip(" /") for p in parts[idx + 1 :] if p.strip(" /")]
        key = sym
        n = 2
        while key in rows:
            key = f"{sym}#{n}"
            n += 1
        rows[key] = {"sec": sec, "label": label, "unit": unit, "vals": vals}
    return {"rows": rows, "notes": notes}


def _one_case(path: Path) -> dict:
    """一案一个 COM 会话。"""
    import win32com.client as client

    ks = client.Dispatch("KISSsoftCOM.KISSsoft")
    try:
        ks.SetSilentMode(True)
        ks.GetModule(MODULE, True)
        ks.LoadFile(str(path))
        if _gv(ks, ANCHOR) is None:
            raise SystemExit(f"[{path.name}] 锚键 {ANCHOR} 为空（未载入？）")
        ok = bool(ks.CalculateRetVal())
        row: dict = {"file": path.name, "calc": ok}
        if not ok:
            return row
        row["inputs"] = {k: v for k, v in ((k, _gv(ks, k)) for k in INPUT_KEYS)
                         if v is not None}
        row["results"] = {k: v for k, v in ((k, _gv(ks, k)) for k in RESULT_KEYS)
                          if v is not None}
        with tempfile.TemporaryDirectory(prefix="kisssoft_z11_") as td:
            out = Path(td) / "Z011Le0.rtf"
            ks.ReportWithParameters(str(REPORT_TEMPLATE), str(out), 0, 0)
            text = rtf2text.rtf_to_text(out.read_bytes())
        row["report"] = parse_report(text)
        return row
    finally:
        try:
            ks.ReleaseModule()
        except Exception:  # noqa: BLE001, S110
            pass
        del ks


#: 自动选跨齿数复核：文件里保存的 KM.k 是有效值时 KISSsoft 原样沿用（人工 / 历史指定，
#: 即使微调 x 也不重选），只有 KM.k=0（或 99）才触发自动选 k——官方算例的 KM.k 因此
#: 不一定是自动规则的结果（08a 存 11，自动选 13）。第二遍按 KM.k=0 重算，只取 KM 族
#: 结果，落 ``auto_k``；pyffalo 的 k 规则对账以它为准。
AUTO_K_KEYS = tuple(k for k in RESULT_KEYS if k.startswith(_R0 + "KM."))


def _read_utf16(path: Path) -> str:
    """KISSsoft 算例文件（UTF-16 + BOM）→ 文本；缺 BOM 时带文件名报错。"""
    try:
        return path.read_bytes().decode("utf-16")
    except UnicodeError as exc:
        raise SystemExit(f"{path}: 不是带 BOM 的 UTF-16 文件（{exc}）") from exc


def _auto_k(path: Path) -> dict:
    """第二遍：KM.k=0 触发自动选跨齿数（一案一个 COM 会话，变体落临时目录）。"""
    import win32com.client as client

    text = _read_utf16(path)
    text, n = re.subn(r"(?m)^(ZR\[0\]\.KM\.k=)[-0-9.eE+]+", r"\g<1>0", text)
    if n != 1:
        raise SystemExit(f"[{path.name}] ZR[0].KM.k 行命中 {n} 次（应为 1），金样保持原样")
    row: dict = {}
    with tempfile.TemporaryDirectory(prefix="kisssoft_z11_k_") as td:
        variant = Path(td) / path.name
        variant.write_bytes(text.encode("utf-16"))
        ks = client.Dispatch("KISSsoftCOM.KISSsoft")
        try:
            ks.SetSilentMode(True)
            ks.GetModule(MODULE, True)
            ks.LoadFile(str(variant))
            ok = bool(ks.CalculateRetVal())
            row["calc"] = ok
            if ok:
                row["results"] = {
                    k: v for k, v in ((k, _gv(ks, k)) for k in AUTO_K_KEYS)
                    if v is not None}
        finally:
            try:
                ks.ReleaseModule()
            except Exception:  # noqa: BLE001, S110
                pass
            del ks
    return row


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    sel = [a for a in argv if not a.startswith("-")]
    files = sorted(p for p in KS_EX.glob("*.Z11"))
    if not files:
        raise SystemExit(f"未找到 Z11 算例：{KS_EX}")
    if sel:  # 试跑：按文件名前缀选案，结果落临时目录，不碰金样
        files = [p for p in files if any(p.name.startswith(s) for s in sel)]
    out = GOLDEN if not sel else Path(tempfile.gettempdir()) / "kisssoft_z11_trial.json"
    cases: dict[str, dict] = {}
    failed: list[str] = []
    for path in files:
        name = _slug(path.stem)
        row = _one_case(path)
        if not row["calc"]:
            failed.append(name)
            print(f"  {name}: {path.name}  CalculateRetVal=False（记 calc=false）")
        else:
            missing = [k for k in ("ZR[0].d", "ZR[0].dB", "ZR[0].Mass.nul")
                       if row["results"][k] is None]
            if missing:
                raise SystemExit(f"[{name}] 结果变量缺失 {missing}，金样保持原样")
            n_hit = sum(1 for v in row["results"].values() if v is not None)
            auto = _auto_k(path)
            row["auto_k"] = auto
            if not auto["calc"] or auto["results"].get(_R0 + "KM.k.nul") is None:
                raise SystemExit(f"[{name}] 自动选 k 复核遍算废 / 缺 ZR[0].KM.k，"
                                 "金样保持原样")
            print(f"  {name}: {path.name}  结果命中 {n_hit}/{len(RESULT_KEYS)}，"
                  f"报告行 {len(row['report']['rows'])}，自动 k "
                  f"{auto['results'][_R0 + 'KM.k.nul']:g}"
                  f"（文件存 {row['inputs'][_R0 + 'KM.k']:g}）")
        cases[name] = row
    lost = [n for n in REQUIRED if n not in cases or not cases[n]["calc"]]
    if lost and not sel:
        raise SystemExit(f"必需算例算废 / 缺失 {lost}，金样保持原样")
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {"source": SOURCE, "harvest": HARVEST, "note": NOTE, "module": MODULE,
               "report_template": REPORT_TEMPLATE.name, "cases": cases}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(cases) - len(failed)}/{len(cases)} 案算通 → {out}"
          + (f"；算废 {failed}" if failed else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
