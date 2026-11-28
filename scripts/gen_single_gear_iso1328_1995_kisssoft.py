"""KISSsoft Z011「ISO 1328-1:1995 版公差」参数扫描金样（COM 文件变体）。

pyffalo 侧消费方：`SingleGear.IsoVersion=1995` / `_core._iso1328_1_tolerances_1995`——
KISSsoft 勾选 `RechSt.TolISO1328v1995` 后的 14 项啮合公差是查表制（区间几何均值），
公式没有文档，只能靠 KISSsoft 自身数值反推并钉住。
落点：`tests/golden/single_gear/kisssoft_z11_iso1328_1995.json`。

做法：官方算例 01（直齿，αn 20°）的文件变体，`RechSt.TolISO1328v1995=true`，逐点改
`ZS.Geo.mn` / `ZR[0].z` / `ZR[0].b` / `ZR[0].Vqual`，一条记录一个 COM 会话，读
`ZR[0].Tol.*` 的 GetVar 全精度值。扫描组（见 SCAN）：
- d / mn / b / db：标准范围内分档 × 多等级（同点各等级的舍入区间取交集可提高反推精度）；
- bx / dx / mnx / mnl / mnh / bh：b、d、mn 超出标准范围时的延伸行为。
改输入一律文件变体（锚定行首替换，命中数 ≠ 1 即废），不要 SetVar（陈旧值陷阱）。

已由本扫描数值定案、回灌 `docs/KISSSOFT.md` Z11 专项节的口径：
- 区间端点 d = (5, 20, 50, 125, 280, 560, 1000)、mn = (0.5, 2, 3.5, 6, 10)、
  b = (4, 10, 20, 40, 80, 160, 250) mm，取所在区间的几何均值；Q5 基准式 × 2^((Q−5)/2)，
  再按 0.1 / 0.5 / 1 步长舍入；
- 范围外：d > 1000 继续按 1.6 倍几何区间外推；mn < 0.4 用实际值、0.4–0.49 取 0.5、
  mn > 10 分档 (10, 16] / (16, 25] / (25, 40]；b < 4 用实际值、(250, 400] / (400, 650] /
  (650, 1000] 分档、b > 1000 恒定。

用法：``python scripts/gen_single_gear_iso1328_1995_kisssoft.py``（本机 KISSsoft 2026 +
空闲席位；每条约 10–25 s，共 273 条，可重复运行——按 tag 续跑）。
``--from-jsonl <路径>``：把既有扫描记录（``{"tag", "sets", "vars"|"error"}`` 每行一条）
转成本金样，不再调 COM。算废的点（z=5 时 d<5：CalculateRetVal=False）记 ``"calc": false``。
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

from gen_single_gear_kisssoft import _gv

import pyffalo_root

REPO = pyffalo_root.repo_root()
GOLDEN = REPO / "tests/golden/single_gear/kisssoft_z11_iso1328_1995.json"
KS_EX = Path("C:/KISSsoft 2026/example")
MODULE = "Z011"
CASE_PREFIX = "01"
ALPHAN_DEG = 20.0                     # 算例 01 压力角（直齿）

VARS = tuple("ZR[0].Tol." + k for k in (
    "fp", "fpe", "Fp", "Fpz8", "fu", "ff", "fHa", "Ff", "ffb", "fHb", "Fb", "Fr",
    "Fi1", "fi1", "Fi2", "fi2", "FidT", "fidT", "FidT2", "fidT2"))

BASE = {"RechSt.TolISO1328v1995": "true"}


def _scan() -> list[tuple[str, dict]]:
    """(tag, 改写的文件键) 全表；tag 前缀 = 扫描组。"""
    out: list[tuple[str, dict]] = []

    def add(tag: str, q: int, **kw: object) -> None:
        out.append((f"{tag}_q{q}", {**BASE, "ZR[0].Vqual": q, **kw}))

    for z in (12, 35, 90, 200, 450, 800):              # d：mn=1, b=10 × Q1–6
        for q in (1, 2, 3, 4, 5, 6):
            add(f"d{z}", q, **{"ZR[0].z": z})
    for mn in (0.6, 1.0, 1.4, 1.8, 2.2, 2.6, 3.0, 3.6, 4.2, 5.0, 6.5, 8.0, 9.0):
        z = round(200.0 / mn)                           # mn：d 留在 125–280 档 × Q1–5
        for q in (1, 2, 3, 4, 5):
            add(f"mn{mn}", q, **{"ZS.Geo.mn": mn, "ZR[0].z": z})
    for b in (4, 6, 8, 10, 12, 16, 20, 25, 32, 40, 50, 63, 80, 100, 125, 160, 200, 250,
              315, 400):
        for q in (3, 5):                                # b：mn=1, z=35
            add(f"b{b}", q, **{"ZR[0].b": b, "ZR[0].z": 35})
    for z in (35, 200, 800):                            # d × b 交叉
        for b in (16, 63, 200):
            for q in (3, 5):
                add(f"db{z}_{b}", q, **{"ZR[0].z": z, "ZR[0].b": b})
    for b in (1, 2, 3, 3.9, 251, 260, 280, 300, 315, 400, 500, 630, 800, 1000, 1200, 1600):
        for q in (3, 5):                                # bx：b 超出 4–250
            add(f"bx{b}", q, **{"ZR[0].b": b, "ZR[0].z": 35})
    for z in (4, 5, 6, 1001, 1050, 1100, 1250, 1500, 2000, 3000, 5000):
        for q in (3, 5):                                # dx：d 超出 5–1000
            add(f"dx{z}", q, **{"ZR[0].z": z})
    for mn in (0.3, 0.4, 0.45, 0.5, 0.51, 10.1, 11, 12, 15, 20):
        z = round(200.0 / mn)                           # mnx：mn 超出 0.5–10
        for q in (3, 5):
            add(f"mnx{mn}", q, **{"ZS.Geo.mn": mn, "ZR[0].z": z})
    for mn in (0.1, 0.2, 0.25, 0.32, 0.35, 0.38):       # mnl：mn < 0.5
        z = round(200.0 / mn)
        for q in (3, 5):
            add(f"mnl{mn}", q, **{"ZS.Geo.mn": mn, "ZR[0].z": z})
    for mn, z in ((16, 12), (18, 11), (22, 9), (25, 8), (30, 7), (40, 6)):
        for q in (3, 5):                                # mnh：mn > 10
            add(f"mnh{mn}", q, **{"ZS.Geo.mn": mn, "ZR[0].z": z})
    for b in (1001, 1050, 1100, 1250, 1400, 2000, 2500, 4000):
        for q in (3, 5):                                # bh：b > 1000
            add(f"bh{b}", q, **{"ZR[0].b": b, "ZR[0].z": 35})
    return out


HARVEST = "python scripts/gen_single_gear_iso1328_1995_kisssoft.py"

SOURCE = (
    "KISSsoft 2026 Z011 官方算例 01（直齿 αn 20°）的文件变体：RechSt.TolISO1328v1995=true，"
    "逐点改 ZS.Geo.mn / ZR[0].z / ZR[0].b / ZR[0].Vqual；COM GetVar 读 ZR[0].Tol.*（ISO 1328-1 "
    "14 项 + ISO 1328-2 径向综合 6 项，µm，已按 KISSsoft 规则舍入）。"
)

NOTE = (
    "一条记录一个 COM 会话：Dispatch → SetSilentMode → GetModule('Z011', True) → LoadFile → "
    "CalculateRetVal → GetVar → ReleaseModule；分度圆 d = mn·z（直齿；ZR[0].d / KM.d 的 "
    "GetVar 为空）。\n"
    "pyffalo 对账：_core.iso1328_1_tolerances(d, mn, b, 20, Q, version=1995) 的 fpt/fpb/Fp/fu/ffa/"
    "fHa/Fa/ffb/fHb/Fb/Fr/Fis/fis ↔ Tol.fp/fpe/Fp/fu/ff/fHa/Ff/ffb/fHb/Fb/Fr/Fi1/fi1 逐位；"
    "Fpz8 KISSsoft 另有随 z 的未公开式、ISO 1328-2 六项两版相同（主金样已对账），本扫描不对账。"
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


def _one(text: str, tag: str, attempts: int = 6) -> dict:
    """一条记录一个 COM 会话；导出偶发崩溃（服务器出现意外情况）重试。"""
    import win32com.client as client

    last: Exception | None = None
    for _ in range(attempts):
        fd, var = tempfile.mkstemp(suffix=".Z11", prefix=f"ks_iso_{tag}_")
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-16"))
        ks = client.Dispatch("KISSsoftCOM.KISSsoft")
        try:
            ks.SetSilentMode(True)
            ks.GetModule(MODULE, True)
            ks.LoadFile(var)
            if not bool(ks.CalculateRetVal()):
                return {"calc": False}
            return {"calc": True,
                    "vars": {k: v for k, v in ((k, _gv(ks, k)) for k in VARS) if v is not None}}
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


def _record(tag: str, sets: dict, row: dict) -> dict:
    mn = float(sets.get("ZS.Geo.mn", 1.0))
    z = int(sets.get("ZR[0].z", 0) or 0)
    rec: dict = {"tag": tag, "mn": mn, "z": z, "d": round(mn * z, 9),
                 "b": float(sets.get("ZR[0].b", 10.0)),
                 "Q": int(sets["ZR[0].Vqual"]), "calc": bool(row.get("calc"))}
    if row.get("calc"):
        rec["tol"] = {k.split(".")[-1]: float(v) for k, v in row["vars"].items()
                      if v is not None and k.startswith("ZR[0].Tol.")}
    return rec


def main() -> int:
    argv = sys.argv[1:]
    rows: dict[str, dict] = {}
    if argv[:1] == ["--from-jsonl"]:
        for ln in Path(argv[1]).read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                rows[r["tag"]] = ({"calc": False} if "vars" not in r
                                  else {"calc": True, "vars": r["vars"]})
    else:
        base = _case_path(CASE_PREFIX).read_bytes().decode("utf-16")
        done = {r["tag"] for r in json.loads(GOLDEN.read_text(encoding="utf-8"))["records"]} \
            if "--resume" in argv and GOLDEN.exists() else set()
        for tag, sets in _scan():
            if tag in done:
                continue
            t0 = time.time()
            rows[tag] = _one(_set_keys(base, sets), tag)
            print(tag, "ok" if rows[tag]["calc"] else "calc=False", f"{time.time() - t0:.1f}s",
                  flush=True)
    scan = dict(_scan())
    missing = sorted(set(scan) - set(rows))
    if missing:
        raise SystemExit(f"缺少 {len(missing)} 条记录: {missing[:8]} …")
    records = [_record(tag, scan[tag], rows[tag]) for tag in sorted(scan)]
    keys = {k: "ZR[0].Tol." + k
            for k in next((r["tol"] for r in records if r["calc"]), {})}
    out = {
        "source": SOURCE, "harvest": HARVEST, "note": NOTE, "module": MODULE,
        "case": _case_path(CASE_PREFIX).name, "alphan_deg": ALPHAN_DEG,
        "keys": keys, "records": records,
    }
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                      encoding="utf-8")
    n_ok = sum(r["calc"] for r in records)
    print(f"写入 {GOLDEN}（{GOLDEN.stat().st_size / 1024:.1f} KB，{n_ok}/{len(records)} 条有效）")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
