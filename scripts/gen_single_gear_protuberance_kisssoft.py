"""KISSsoft Z011 凸角滚刀（protuberance hob）单阶段齿根金样收割（COM 文件变体）。

pyffalo 侧消费方：`SingleGear` 的 `h_pr` / `alpha_pr`（单阶段凸角）与两阶段
`Hob_hprP` / `Hob_alf_prP` 预加工滚刀——凸角滚刀的刀尖圆心、αpr 刃展成渐开线与
齿根成形圆 dFf 规则没有公开公式，只能靠 KISSsoft 自身数值定案。
落点：`tests/golden/single_gear/kisssoft_z11_protuberance.json`。

做法：官方算例 05（Spur Protuberance，mn 2.5 / z 45 / αn 20°，两阶段「凸角滚刀预加工 +
展成磨齿面」）的滚刀不变，文件变体改成**单阶段凸角滚齿**——
`ZR[0].Tool.finishing=true`、`ZR[0].Tool.q=0`、`ZR[0].Tool.qTol=0`——再各取三个变位
（文件原 x；x=0.10；x=0.171625 ≈ 两阶段案的预加工变位 xEV），每个变体一个 COM 会话。
改输入一律文件变体（锚定行首替换，命中数 ≠ 1 即废），不要 SetVar（陈旧值陷阱）。

已由本金样数值定案、回灌 `docs/KISSSOFT.md` Z11 专项节的规则：
- 刀尖圆 ρa = ρaP0·mn，圆心切刀顶线并切 αprP0 凸角刃（腰在深度 (haP0−hprP0)·mn）；
- 凸角刃展成 = 基圆 d·cos(αpr_t) 的渐开线（tan αpr_t = tan αprP0 / cosβ），
  其齿槽半角常数由摆线端点定；
- dFf/2 = 齿根各包络（刀尖摆线、αpr 渐开线、主渐开线）中周向最薄者换成主渐开线的
  最低半径：A 型 = 摆线与主渐开线交点，B 型 = αpr 渐开线与主渐开线交点（根切缺口）。

用法：``python scripts/gen_single_gear_protuberance_kisssoft.py``（本机 KISSsoft 2026 +
空闲席位；每个变体约 10 s）。算废的变体（CalculateRetVal=False）记 ``"calc": false``。
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

import rtf2text
from gen_single_gear_kisssoft import _gv, parse_report

import pyffalo_root

REPO = pyffalo_root.repo_root()
GOLDEN = REPO / "tests/golden/single_gear/kisssoft_z11_protuberance.json"
KS_EX = Path("C:/KISSsoft 2026/example")
REPORT_TEMPLATE = Path("C:/KISSsoft 2026/rpt/Z011Le0.RPT")
MODULE = "Z011"
CASE_PREFIX = "05"

#: 变体 slug → 改写的 ZR[0].x.nul（None = 文件原值不动）
VARIANTS: dict[str, float | None] = {
    "05_fin_x_file": None,
    "05_fin_x_0p1": 0.1,
    "05_fin_x_0p171625": 0.171625,
}
SINGLE_STAGE = {
    "ZR[0].Tool.finishing": "true",
    "ZR[0].Tool.q": 0,
    "ZR[0].Tool.qTol": 0,
}

_R0 = "ZR[0]."
_TRI = ("nul", "E", "i")
INPUT_KEYS = [
    "ZS.Geo.mn", "ZS.Geo.alfn", "ZS.Geo.beta",
    _R0 + "z", _R0 + "x.nul", _R0 + "b", _R0 + "di", _R0 + "kXmn", _R0 + "Vqual", _R0 + "Qpre",
    *[_R0 + k + "." + s for k in ("As", "Ada", "Adf") for s in _TRI],
    _R0 + "Tool.type", _R0 + "Tool.finishing", _R0 + "Tool.q", _R0 + "Tool.qTol",
    _R0 + "KM.k", _R0 + "KM.DMeff",
    *[_R0 + "Tool.Hob." + k for k in (
        "mn", "alf_n", "haP0", "hfP0", "rhoaP0", "rhofP0", "hprP0", "alf_prP0", "hFfP0",
        "alf_KP0", "topping", "sP0")],
]
RESULT_KEYS = [
    _R0 + "d", _R0 + "dB", _R0 + "H", _R0 + "l_FaFf.nul", _R0 + "UnderCut",
    *[_R0 + k + "." + s for k in ("da", "df", "dFa", "dNa", "dNf0", "x", "san", "sFan", "efn")
      for s in _TRI],
    *[_R0 + "KM." + k + "." + s for k in ("sn", "ha", "Wk", "MdK", "MrK") for s in _TRI],
]

HARVEST = "python scripts/gen_single_gear_protuberance_kisssoft.py"

SOURCE = (
    "KISSsoft 2026 Z011 官方算例 05（Spur Protuberance）的文件变体：滚刀不变，"
    "ZR[0].Tool.finishing=true / q=0 / qTol=0 改为单阶段凸角滚齿，三个变位；"
    "COM GetVar 全精度（输入 + 结果三态 nul/E/i）+ 英文公制报告 Z011Le0.RPT 解析。"
)

NOTE = (
    "一个变体一个 COM 会话：Dispatch → SetSilentMode → GetModule('Z011', True) → LoadFile → "
    "CalculateRetVal → GetVar → ReportWithParameters(Z011Le0.RPT, type 0 RTF) → ReleaseModule。\n"
    "单阶段案报告只有 4.1 一节（无 4.1.1 预加工 / 4.1.2 终加工之分）：\n"
    "dFf = ZR[0].dNf0 三态（GetVar 全精度）；ρmin.e/i、a0(.e/i) 为 report-only（3 位小数）。\n"
    "pyffalo 对账：Profile='Custom'，h_fp = haP0、rho_fp = rhoaP0、h_ap = hfP0、"
    "h_pr = hprP0、alpha_pr = alf_prP0（°），Asn_e/Asn_i = As.E/As.i，Ada_e/Ada_i = Ada.E/Ada.i；\n"
    "齿顶缩短 kXmn pyffalo 无对应入参，da 及其派生量（dFa / Linv / hac）不对账。"
)


def _case_path(prefix: str) -> Path:
    hits = sorted(f for f in os.listdir(KS_EX)
                  if f.lower().endswith(".z11") and f.split(" ", 1)[0] == prefix)
    if len(hits) != 1:
        raise SystemExit(f"算例前缀 {prefix!r} 命中 {len(hits)} 个: {hits}")
    return KS_EX / hits[0]


def _set_keys(text: str, sets: dict[str, object]) -> str:
    for key, val in sets.items():
        pat = re.compile(rf"^{re.escape(key)}=[^¶\r\n]*¶", re.M)
        n = len(pat.findall(text))
        if n != 1:
            raise SystemExit(f"键 {key!r} 命中 {n} 次")
        text = pat.sub(lambda _m, k=key, v=val: f"{k}={v}¶", text)
    return text


def _one_variant(text: str, tag: str) -> dict:
    """一个变体一个 COM 会话（变体先写盘再载入）。"""
    import win32com.client as client

    fd, var = tempfile.mkstemp(suffix=".Z11", prefix=f"ks_prot_{tag}_")
    with os.fdopen(fd, "wb") as f:
        f.write(text.encode("utf-16"))
    ks = client.Dispatch("KISSsoftCOM.KISSsoft")
    try:
        ks.SetSilentMode(True)
        ks.GetModule(MODULE, True)
        ks.LoadFile(var)
        ok = bool(ks.CalculateRetVal())
        row: dict = {"calc": ok}
        if not ok:
            return row
        row["inputs"] = {k: v for k, v in ((k, _gv(ks, k)) for k in INPUT_KEYS)
                         if v is not None}
        row["results"] = {k: v for k, v in ((k, _gv(ks, k)) for k in RESULT_KEYS)
                          if v is not None}
        with tempfile.TemporaryDirectory(prefix="kisssoft_prot_") as td:
            out = Path(td) / "Z011Le0.rtf"
            ks.ReportWithParameters(str(REPORT_TEMPLATE), str(out), 0, 0)
            for _ in range(40):
                if out.exists() and out.stat().st_size > 0:
                    break
                time.sleep(0.25)
            row["report"] = parse_report(rtf2text.rtf_to_text(out.read_bytes()))
        return row
    finally:
        try:
            ks.ReleaseModule()
        except Exception:  # noqa: BLE001
            pass
        del ks
        os.remove(var)


def main() -> int:
    src = _case_path(CASE_PREFIX)
    base = src.read_bytes().decode("utf-16")
    cases: dict[str, dict] = {}
    for slug, x in VARIANTS.items():
        sets = dict(SINGLE_STAGE)
        if x is not None:
            sets["ZR[0].x.nul"] = x
        t0 = time.time()
        row = _one_variant(_set_keys(base, sets), slug)
        row["file"] = src.name
        row["variant"] = sets
        if not row["calc"]:
            print(f"[{slug}] CalculateRetVal=False（{time.time() - t0:.1f}s）", file=sys.stderr)
        else:
            d = row["results"]
            print(f"[{slug}] x={row['inputs']['ZR[0].x.nul']:.6f} dNf0="
                  f"{d.get('ZR[0].dNf0.nul'):.6f}/{d.get('ZR[0].dNf0.E'):.6f}/"
                  f"{d.get('ZR[0].dNf0.i'):.6f}（{time.time() - t0:.1f}s）")
        cases[slug] = row
    out = {
        "source": SOURCE, "harvest": HARVEST, "note": NOTE,
        "module": MODULE, "report_template": REPORT_TEMPLATE.name, "cases": cases,
    }
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                      encoding="utf-8")
    print(f"写入 {GOLDEN}（{GOLDEN.stat().st_size / 1024:.1f} KB）")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
