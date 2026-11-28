"""KISSsoft Z011 齿形导出（COM：CalculateToothForm → ExportToothForm）+ 齿根过渡曲线金样收割。

pyffalo 侧消费方：`SingleGear`（components/gear/_core.py 的 `_hob_trochoid` 圆柱面包络摆线）。
落点：`tests/golden/single_gear/kisssoft_z11_toothform.json`（极坐标齿根过渡曲线点列，
与 `kisssoft_z11.json` 的标量金样互补——标量只钉得住 dFf 一个点，点列钉得住整条曲线）。

COM 机制（实测，后续会话勿踩）：
- 链路必须是 CalculateRetVal → CallFunc("CalculateToothForm") → CallFunc("ExportToothForm")。
  缺 CalculateToothForm 时 ExportToothForm 只生成 0 字节文件，随后 COM 服务崩溃
  （com_error -2147417851「服务器出现意外情况」）。两个 CallFunc 都返回 None、约 0 s。
- 导出设置不走 SetVar，走算例文件变体键：`ZS.ExportTF.{folder,file,decimals,reducePoints,
  removeDuplicates,sections,format,option,delimiter,sliceSelection,slicePos,...}`；file 不带
  扩展名（KISSsoft 补 .txt）。公差位是另一组键 `ZF.snTol` / `ZF.dTol`（互相独立）：
  1 = 均值 m，2 = E 态（齿厚上偏差 / 最大材料），3 = 公称；i 态未取到（与 E 对称，不需要）。
  公称齿厚用 `ZF.snTol=3` + `ZF.dTol=1`（齿根公差位跟随齿厚公差位，dTol 只管齿顶）。
- **导出调用偶发崩溃（KISSsoft 侧缺陷，与输入无关）**：CallFunc("ExportToothForm") 留下
  0 字节文件后 COM 服务以 0xc0000005（VCRUNTIME140.dll）崩掉，同一输入重跑成功率在
  ~25% 与 ~100% 之间随时段漂移（10:17 起明显变差）。已排除：服务进程复用、路径、调用间
  等待 / 消息泵 / 随机抖动、资源、杀软实时保护之外的环境项、调试日志（成败两次逐行同构）。
  **本脚本一律失败即换新服务重试**（`attempts` 次、随机短停）；此前记成「必崩的组合」
  （sections=2、snTol/dTol=0、某些 dTol=3、06 滚–磨算例）很可能只是撞上这次偶发崩溃，
  偶发失败不要下「组合非法」的结论——重试几次再判。
- `ZS.ExportTF.sections`：0（默认）/3 = 端面；1 = 法向（极坐标下与端面不可比）；2 未见成功。
- 两阶段算例（如 17 滚磨）默认导出的是**预加工**齿形（含磨量，齿厚偏大）；`option` 0/1 同、
  2 = 半齿——最终工序的选取方式尚未找到，两阶段算例不要拿导出齿形对账。
- 导出文本：行 1 表头（中文丢失成 '?'），行 2 `X [mm],Y [mm]`，其后 `x,y`（decimals 位）。
  一个完整齿、逆时针：从左侧齿槽中线（X<0）沿左齿面上升、过齿顶、沿右齿面回到右侧齿槽
  中线；齿中线 = +y 轴，原点 = 轮心。连续重复点 = 分段接缝。段序与 pyffalo 的 8 段
  groups 对应（平底齿根）：0 根圆弧 / 1 过渡曲线 / 2 渐开线 / 3+4 齿顶弧 / 5 镜像渐开线 /
  6 镜像过渡曲线 / 7 根圆弧；满圆角齿根无平底，轮廓自齿槽中线起。

用法（本机 KISSsoft 2026 + 空闲席位，每案约 10 s）：
  python scripts/kisssoft_toothform_export.py                     # 收割金样（幂等）
  python scripts/kisssoft_toothform_export.py export <算例前缀> [ZF.snTol=3 ...]
                                                                 [--out DIR] [--attempts N]
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

import pyffalo_root

REPO = pyffalo_root.repo_root()
GOLDEN = REPO / "tests/golden/single_gear/kisssoft_z11_toothform.json"
KS_EX = Path("C:/KISSsoft 2026/example")
MODULE = "Z011"

# 算例前缀 → 公差位变体键 + 齿根过渡曲线所在段序（单阶段、无齿廓修形的算例才可比）
CASES = {
    "01": {
        "sets": {"ZF.snTol": "3", "ZF.dTol": "3"},
        "fillet_segs": [1],
        "note": "01 Spur 直齿、平底齿根（段 0/7 为根圆弧），公称态；过渡曲线 = 段 1",
    },
    "16": {
        "sets": {"ZF.snTol": "3", "ZF.dTol": "1"},
        "fillet_segs": [0],
        "note": "16 Helical β=29°、满圆角齿根（轮廓自齿槽中线起、无平底），公称齿厚 + 均值齿顶；"
                "过渡曲线 = 段 0（段 1 为 11 点的齿廓鼓形 Caf 混入段，pyffalo 无修形，不对账）",
    },
}


def case_path(prefix: str) -> Path:
    hits = sorted(f for f in os.listdir(KS_EX)
                  if f.lower().endswith(".z11") and f.split(" ", 1)[0] == prefix)
    if len(hits) != 1:
        raise SystemExit(f"算例前缀 {prefix!r} 命中 {len(hits)} 个: {hits}")
    return KS_EX / hits[0]


def _read_utf16(path: Path) -> str:
    """KISSsoft 算例文件（UTF-16 + BOM）→ 文本；缺 BOM 时带文件名报错。"""
    try:
        return path.read_bytes().decode("utf-16")
    except UnicodeError as exc:
        raise SystemExit(f"{path}: 不是带 BOM 的 UTF-16 文件（{exc}）") from exc


def _case_text(prefix: str) -> str:
    return _read_utf16(case_path(prefix))


def set_key(text: str, key: str, val: object) -> str:
    pat = re.compile(rf"^{re.escape(key)}=[^¶\r\n]*¶", re.M)
    if len(pat.findall(text)) != 1:
        raise SystemExit(f"键 {key!r} 命中 {len(pat.findall(text))} 次")
    return pat.sub(lambda _m: f"{key}={val}¶", text)


def export_toothform(prefix: str, sets: dict[str, str] | None, out_dir: Path,
                     attempts: int = 12) -> Path:
    """导出一个算例的齿形到 ``out_dir/tf.txt``；返回文本路径。

    导出偶发崩溃（见模块 docstring）→ 每次尝试用全新的 COM 服务，失败即重试，
    最多 ``attempts`` 次；每次失败打印一行到 stderr。``CalculateRetVal=False`` 不重试。
    """
    import random

    last: Exception | None = None
    for i in range(1, max(1, attempts) + 1):
        try:
            return _export_once(prefix, sets, out_dir)
        except _CalcFalse:
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"[{prefix}] 导出第 {i}/{attempts} 次失败：{e}", file=sys.stderr, flush=True)
            _reap_lingering()
            time.sleep(random.uniform(0.5, 2.0))
    raise RuntimeError(f"{prefix}: 导出连续 {attempts} 次失败（KISSsoft 导出偶发崩溃）") from last


def _reap_lingering(wait: float = 8.0) -> None:
    """崩溃后残留的无头 COM 服务（KISSsoftCOM*.exe，本脚本自己拉起的；崩溃后 WER 收集转储
    会让进程多挂十几秒并占着席位）——先等它自行退出，仍不退再结束它。只针对 COM 服务进程，
    不动用户的 KISSsoft.exe 界面。"""
    import csv
    import io
    import subprocess

    def pids() -> list[int]:
        res = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq KISSsoftCOM*", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, errors="replace", check=False,
        )
        out = [int(row[1]) for row in csv.reader(io.StringIO(res.stdout.strip()))
               if len(row) > 1 and row[1].isdigit()]
        return out

    deadline = time.time() + wait
    while (left := pids()) and time.time() < deadline:
        time.sleep(0.5)
    for pid in left:
        print(f"结束残留的 COM 服务进程 pid={pid}", file=sys.stderr, flush=True)
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False)


class _CalcFalse(RuntimeError):
    """CalculateRetVal=False（算例本身算不通，不重试）。"""


def _export_once(prefix: str, sets: dict[str, str] | None, out_dir: Path) -> Path:
    """单次导出（一个全新的 COM 服务会话）。"""
    import win32com.client

    # 相对路径会被 KISSsoft 按它自己的工作目录解释 → 调用不报错却静默不出文件
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    text = _case_text(prefix)
    vals = {"ZS.ExportTF.folder": str(out_dir), "ZS.ExportTF.file": "tf",
            "ZS.ExportTF.decimals": "10", "ZS.ExportTF.reducePoints": "false",
            "ZS.ExportTF.removeDuplicates": "false", **(sets or {})}
    for key, val in vals.items():
        text = set_key(text, key, val)
    out = out_dir / "tf.txt"
    out.unlink(missing_ok=True)
    fd, var = tempfile.mkstemp(suffix=".Z11", prefix=f"ks_{prefix}_")
    with os.fdopen(fd, "wb") as f:
        f.write(text.encode("utf-16"))          # 恰好一个 BOM（手拼 b"\\xff\\xfe" 会双 BOM → 算废）
    ks = win32com.client.Dispatch("KISSsoftCOM.KISSsoft")
    try:
        ks.SetSilentMode(True)
        ks.GetModule(MODULE, True)
        ks.LoadFile(var)
        if not ks.CalculateRetVal():
            raise _CalcFalse(f"{prefix}: CalculateRetVal=False")
        ks.CallFunc("CalculateToothForm")
        ks.CallFunc("ExportToothForm")
    finally:
        try:
            ks.ReleaseModule()
        except Exception:  # noqa: BLE001
            pass
        del ks
        os.remove(var)
    for _ in range(40):
        if out.exists() and out.stat().st_size > 0:
            break
        time.sleep(0.25)
    if not out.exists() or out.stat().st_size == 0:
        raise RuntimeError(f"{prefix}: 未生成 {out}（导出调用返回了却没有写出文件）")
    return out


def parse_toothform(path: Path) -> list[list[tuple[float, float]]]:
    """导出文本 → 分段点列（轮心系 x,y；连续重复点 = 段接缝）。"""
    lines = path.read_bytes().decode("latin-1").splitlines()
    pts: list[tuple[float, float]] = []
    for ln in lines[2:]:
        ln = ln.strip()
        if ln:
            x, y = ln.split(",")[:2]
            pts.append((float(x), float(y)))
    segs: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    for p in pts:
        if cur and p == cur[-1]:
            if len(cur) > 1:
                segs.append(cur)
            cur = [p]
        else:
            cur.append(p)
    if len(cur) > 1:
        segs.append(cur)
    return segs


def polar(points: list[tuple[float, float]]) -> tuple[list[float], list[float]]:
    """轮心系 → (φ [deg]，相对齿中线 +y，左齿面为负；r [mm])。"""
    import math

    phi = [math.degrees(math.atan2(x, y)) for x, y in points]
    r = [math.hypot(x, y) for x, y in points]
    return phi, r


def harvest() -> int:
    cases: dict[str, dict] = {}
    for prefix, cfg in CASES.items():
        t0 = time.time()
        with tempfile.TemporaryDirectory(prefix="kisssoft_tf_") as tmp:
            txt = export_toothform(prefix, cfg["sets"], Path(tmp))
            segs = parse_toothform(txt)
        phi: list[float] = []
        rad: list[float] = []
        for idx in cfg["fillet_segs"]:
            p, r = polar(segs[idx])
            phi += p
            rad += r
        if len(phi) < 10:
            raise SystemExit(f"{prefix}: 过渡曲线点数异常 {len(phi)}")
        m = re.search(r"^ZR\[0\]\.z=([-\d.]+)¶", _case_text(prefix), re.M)
        if m is None:
            raise SystemExit(f"{prefix}: 算例文件未找到 ZR[0].z")
        z = abs(int(round(float(m[1]))))
        cases[prefix] = {
            "file": case_path(prefix).name, "z": z, "tolerance": cfg["sets"],
            "fillet_segs": cfg["fillet_segs"], "n": len(phi),
            "phi_deg": [round(v, 10) for v in phi], "r": [round(v, 10) for v in rad],
            "note": cfg["note"],
        }
        print(f"{prefix}: {len(phi)} 点, z={z}, φ {phi[0]:.5f}..{phi[-1]:.5f}°, "
              f"r {min(rad):.6f}..{max(rad):.6f} mm  ({time.time() - t0:.1f}s)")
    payload = {
        "source": "KISSsoft 2026 Z011 官方算例，COM 齿形导出"
                  "（CalculateToothForm → ExportToothForm）",
        "harvest": "python scripts/kisssoft_toothform_export.py",
        "note": "单齿齿根过渡曲线的极坐标点列：φ = 相对齿中线的角 [deg]（左齿面为负），"
                "r = 半径 [mm]，原点 = 轮心；坐标取自导出文本（10 位小数）。"
                "齿根公差位跟随齿厚公差位（snTol=3 → 公称 df）。",
        "cases": cases,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=1) + "\n"
    if GOLDEN.exists() and GOLDEN.read_text(encoding="utf-8") == text:
        print(f"金样未变：{GOLDEN}")
        return 0
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(text, encoding="utf-8", newline="\n")
    print(f"已写入 {GOLDEN}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] == "harvest":
        return harvest()
    if argv[0] == "export" and len(argv) > 1:
        prefix = argv[1]
        sets = dict(a.split("=", 1) for a in argv[2:] if "=" in a and not a.startswith("--"))
        out = (Path(argv[argv.index("--out") + 1]) if "--out" in argv
               else Path.cwd() / "toothform_out")
        att = int(argv[argv.index("--attempts") + 1]) if "--attempts" in argv else 12
        t0 = time.time()
        txt = export_toothform(prefix, sets, out, attempts=att)
        segs = parse_toothform(txt)
        n = sum(len(s) for s in segs)
        print(f"OK {prefix} {n} 点 {len(segs)} 段  {time.time() - t0:.1f}s  {txt}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
