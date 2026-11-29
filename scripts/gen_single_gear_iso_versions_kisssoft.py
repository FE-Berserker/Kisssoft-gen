"""KISSsoft Z011「ISO 1328-1 两个版本」同一齿轮 A/B 金样（COM 文件变体）。

pyffalo 侧消费方：`SingleGear.IsoVersion`（2013 / 1995）——回答「两个版本的齿轮公差是否
真的有差异」并钉住：同一份官方算例文件只翻转 `RechSt.TolISO1328v1995`（false = 2013 版
解析式、true = 1995 版查表制），其余输入一字不改，分别读 `ZR[0].Tol.*`。
落点：`tests/golden/single_gear/kisssoft_z11_iso_versions_ab.json`。

做法：每个算例两个 COM 会话（各自一个临时文件变体），改输入一律文件变体（锚定行首替换，
命中数 ≠ 1 即废），不要 SetVar（陈旧值陷阱）。几何量（mn / z / b / αn / β / Q）直接从
算例文件键读出写进金样，供 pyffalo 侧按同一几何复算两版公差。

用法：``python scripts/gen_single_gear_iso_versions_kisssoft.py [算例前缀 ...]``
（本机 KISSsoft 2026 + 空闲席位；每会话约 10–25 s；缺省跑 CASES 全表；可重复运行，
结果逐字节幂等）。
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import tempfile
import time

from gen_single_gear_iso1328_1995_kisssoft import VARS, _case_path, _set_keys
from gen_single_gear_kisssoft import _gv

import pyffalo_root

REPO = pyffalo_root.repo_root()
GOLDEN = REPO / "tests/golden/single_gear/kisssoft_z11_iso_versions_ab.json"
MODULE = "Z011"
FLAG = "RechSt.TolISO1328v1995"
VERSIONS = {"2013": "false", "1995": "true"}

#: 算例前缀 → pyffalo 金样 slug（tests/golden/single_gear/kisssoft_z11.json 的键）
CASES = {
    "01": "01_spur",
    "02": "02_spur_plastic",
    "03": "03_helical_form_grinding",
    "08a": "08a_helical_short_lead_hobbing_and_grinding",
    "09": "09_inner_gear_with_shaper",
    "15": "15_helical_twist_ev_s1g1",
    "18": "18_spur_profile_milling",
    "24": "24_spur_tooth_form_steps",
}

HARVEST = "python scripts/gen_single_gear_iso_versions_kisssoft.py"

SOURCE = (
    "KISSsoft 2026 Z011 官方算例的文件变体：同一文件只翻转 RechSt.TolISO1328v1995"
    "（false = ISO 1328-1:2013 解析式，true = ISO 1328-1:1995 查表制），其余输入不改；"
    "COM GetVar 读 ZR[0].Tol.*（ISO 1328-1 14 项 + ISO 1328-2 径向综合 6 项，µm，"
    "已按 KISSsoft 规则舍入）。"
)

NOTE = (
    "一个版本一个 COM 会话：Dispatch → SetSilentMode → GetModule('Z011', True) → LoadFile → "
    "CalculateRetVal → GetVar → ReleaseModule。\n"
    "几何量 mn / z / b / alphan_deg / beta_deg / Q 从算例文件键读出（内齿轮 z 为负，"
    "分度圆直径按 |z|·mn/cosβ）；flag_in_file 是官方文件里该键的原值。\n"
    "pyffalo 对账：同一齿轮两版取值不同的量应占多数（两版确有差异）；"
    "_core.iso1328_1_tolerances(d, mn, b, αn, Q, alphat, version) 的 fpt/fpb/Fp/fu/ffa/fHa/Fa/"
    "ffb/fHb/Fb/Fr/Fis/fis ↔ Tol.fp/fpe/Fp/fu/ff/fHa/Ff/ffb/fHb/Fb/Fr/Fi1/fi1 两版各自逐位；"
    "Fpz8（1995 版随 z 的未公开式）与 ISO 1328-2 六项（两版相同）不在本金样对账范围。"
)

_GEO_KEYS = {"mn": "ZS.Geo.mn", "z": "ZR[0].z", "b": "ZR[0].b",
             "alphan_deg": "ZS.Geo.alfn", "beta_deg": "ZS.Geo.beta", "Q": "ZR[0].Vqual"}


def _geometry(text: str) -> dict:
    """从算例文件键读几何量（角度转成度；每键须恰好命中一次）。"""
    geo: dict = {}
    for name, key in _GEO_KEYS.items():
        pat = re.compile(rf"^{re.escape(key)}=([^¶\r\n]*)¶", re.M)
        hits = pat.findall(text)
        if len(hits) != 1:
            raise SystemExit(f"键 {key!r} 命中 {len(hits)} 次")
        val = float(hits[0])
        if name in ("alphan_deg", "beta_deg"):
            val = math.degrees(val)
        geo[name] = val if name not in ("z", "Q") else int(round(val))
    return geo


def _one(text: str, tag: str, attempts: int = 6) -> dict:
    """一个版本一个 COM 会话；偶发崩溃（服务器出现意外情况）重试。"""
    import win32com.client as client

    last: Exception | None = None
    for _ in range(attempts):
        fd, var = tempfile.mkstemp(suffix=".Z11", prefix=f"ks_ab_{tag}_")
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-16"))            # 恰好一个 BOM，勿再补
        ks = client.Dispatch("KISSsoftCOM.KISSsoft")
        try:
            ks.SetSilentMode(True)
            ks.GetModule(MODULE, True)
            ks.LoadFile(var)
            if not bool(ks.CalculateRetVal()):
                return {"calc": False}
            return {"calc": True,
                    "vars": {k: v for k, v in ((k, _gv(ks, k)) for k in VARS)
                             if v is not None}}
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.0)
        finally:
            try:
                ks.ReleaseModule()
            except Exception:  # noqa: BLE001
                pass
            del ks
            os.remove(var)
    raise SystemExit(f"{tag}: COM 连续失败 {attempts} 次：{last!r}")


def _tol(row: dict) -> dict | None:
    if not row.get("calc"):
        return None
    return {k.split(".")[-1]: float(v) for k, v in row["vars"].items()
            if k.startswith("ZR[0].Tol.")}


def main() -> int:
    argv = [a for a in sys.argv[1:] if not a.startswith("-")]
    prefixes = argv or list(CASES)
    unknown = sorted(set(prefixes) - set(CASES))
    if unknown:
        raise SystemExit(f"未登记的算例前缀: {unknown}（可选 {sorted(CASES)}）")
    cases: dict[str, dict] = {}
    for prefix in prefixes:
        path = _case_path(prefix)
        base = path.read_bytes().decode("utf-16")
        flags = re.findall(rf"^{re.escape(FLAG)}=([^¶\r\n]*)¶", base, re.M)
        if len(flags) != 1:
            raise SystemExit(f"{path.name}: 键 {FLAG!r} 命中 {len(flags)} 次")
        rec: dict = {"file": path.name, "slug": CASES[prefix],
                     "flag_in_file": flags[0].strip().lower() == "true",
                     "calc": {}, "tol": {}, **_geometry(base)}
        for ver, flag in VERSIONS.items():
            t0 = time.time()
            row = _one(_set_keys(base, {FLAG: flag}), f"{prefix}_v{ver}")
            rec["calc"][ver] = bool(row.get("calc"))
            rec["tol"][ver] = _tol(row)
            print(prefix, ver, "ok" if row.get("calc") else "calc=False",
                  f"{time.time() - t0:.1f}s", flush=True)
        cases[CASES[prefix]] = rec
    out = {
        "source": SOURCE, "harvest": HARVEST, "note": NOTE, "module": MODULE,
        "keys": {k.split(".")[-1]: k for k in VARS}, "versions": VERSIONS, "cases": cases,
    }
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                      encoding="utf-8")
    n_ok = sum(all(c["calc"].values()) for c in cases.values())
    print(f"写入 {GOLDEN}（{GOLDEN.stat().st_size / 1024:.1f} KB，{n_ok}/{len(cases)} 案两版齐全）")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
