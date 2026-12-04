"""KISSsoft 2026 Z012 golden harvester for pyffalo ``GearPair`` (cylindrical gear pair, ISO 6336 method B).

One case = one COM session (Dispatch -> SetSilentMode(True) -> GetModule("Z012", True) -> LoadFile(variant)
-> anchor check (ZR[0].z) -> CalculateRetVal() -> GetVar(all report vars) -> ReleaseModule).
All values are taken from GetVar (full precision); RTF reports are not needed.

Usage::

    python gen_gear_pair_kisssoft.py                    # full harvest -> <repo>/tests/golden/gear_pair/kisssoft_z12.json
    python gen_gear_pair_kisssoft.py --trial 3          # first 3 cases -> %TEMP%/kisssoft_z12_trial_<n>.json
    python gen_gear_pair_kisssoft.py --only "01 Spur (ISO 6336),09 Spur With Premachining (Grinding)"
    python gen_gear_pair_kisssoft.py --discover         # case 01, GetVar every var -> <workdir>/discovery_01.json
    python gen_gear_pair_kisssoft.py --keymap           # regenerate <workdir>/key_map.md from the golden file

Each case runs in a worker subprocess (``--worker <job.json>``) so a hanging CalculateRetVal can be
abandoned after ``--timeout`` seconds (default 120 s). Only ``KISSsoftCOM*.exe`` leftovers are ever
terminated - never the user's ``KISSsoft.exe`` GUI.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

MODULE = "Z012"
PROGID = "KISSsoftCOM.KISSsoft"
KS_EX = Path("C:/KISSsoft 2026/example")
DEFAULT_REPO = Path("C:/pyffalo-wt/gear-pair-z12-kisssoft")
MAIN_TREE = Path("C:/pyffalo")
DEFAULT_VARS_JSON = Path(__file__).resolve().parent.parent / "references" / "z12_report_vars.json"
GOLDEN_REL = "tests/golden/gear_pair/kisssoft_z12.json"
SEP = "\u00b6"  # Z12 archive segment separator
COM_EXE_PREFIX = "KISSsoftCOM"  # only processes whose name starts with this prefix are ever terminated
ISO6336_METH_ID = 10029

BASE01 = "01 Spur (ISO 6336)"
ALFN = "0.34906585039886589561"
HOB09 = [  # ZR[0].Tool.Hob.* of case 09 (verified to calculate on 01)
    ["ZR[0].Tool.Hob.mn", 6],
    ["ZR[0].Tool.Hob.alf_n", ALFN],
    ["ZR[0].Tool.Hob.haP0", 1.3857],
    ["ZR[0].Tool.Hob.rhoaP0", 0.2],
    ["ZR[0].Tool.Hob.hfP0", 1.2],
    ["ZR[0].Tool.Hob.rhofP0", 0.001],
    ["ZR[0].Tool.Hob.hprP0", 0],
    ["ZR[0].Tool.Hob.alf_prP0", 0],
    ["ZR[0].Tool.Hob.topping", False],
    ["ZR[0].Tool.Hob.sP0", 1.570796326794896558],
]
SHAPER04 = [  # ZR[0].Tool.PinionCutter.* copied from case 04 gear 2 (external-safe), z0/x0 chosen for z=25
    ["ZR[0].Tool.PinionCutter.automatic", False],
    ["ZR[0].Tool.PinionCutter.mn", 6],
    ["ZR[0].Tool.PinionCutter.alf_n", ALFN],
    ["ZR[0].Tool.PinionCutter.beta", 0],
    ["ZR[0].Tool.PinionCutter.z0", 20],
    ["ZR[0].Tool.PinionCutter.x0", 0],
    ["ZR[0].Tool.PinionCutter.haP0", 1.249750409],
    ["ZR[0].Tool.PinionCutter.hfP0", 1.2],
    ["ZR[0].Tool.PinionCutter.rhoaP0", 0.1],
    ["ZR[0].Tool.PinionCutter.rhofP0", 0],
    ["ZR[0].Tool.PinionCutter.formOfTip", 2],
    ["ZR[0].Tool.PinionCutter.champfer", 0],
    ["ZR[0].Tool.PinionCutter.angle", 0],
    ["ZR[0].Tool.PinionCutter.topping", False],
]


def _c(cid: str, base: str, tier: str) -> dict[str, Any]:
    return {"id": cid, "base": base, "changes": [], "tier": tier}


def _v(tag: str, changes: list[list[Any]], tier: str = "V", insert_after: list[list[str]] | None = None) -> dict[str, Any]:
    case: dict[str, Any] = {"id": f"{BASE01}::{tag}", "base": f"{BASE01}.Z12", "changes": changes, "tier": tier}
    if insert_after:
        case["insert_after"] = insert_after
    return case


# Tier A = ISO 6336 method B gate, B = sub-chain / reference, V = variant of 01.
# Excluded on purpose: 02/05/08/12/test_gears (VDI plastic), 04 (internal), 07 (AGMA), 10 (API 613),
# 13 (GOST), 15 (asymmetric).
CASES: list[dict[str, Any]] = [
    # ---- Tier A ----
    _c("01 Spur (ISO 6336)", "01 Spur (ISO 6336).Z12", "A"),
    _c("03 Double Helical Speed Increaser", "03 Double Helical Speed Increaser.Z12", "A"),
    _c("09 Spur With Premachining (Grinding)", "09 Spur With Premachining (Grinding).Z12", "A"),
    _c("09a Spur With Premachining (Short Lead)", "09a Spur With Premachining (Short Lead).Z12", "A"),
    _c("11 Helical With Flank Fracture (ISO 6336)", "11 Helical With Flank Fracture (ISO 6336).Z12", "A"),
    _c("17 FZG Test A-83-90 Stage 12 (ISO 14635-1)", "17 FZG Test A-83-90 Stage 12 (ISO 14635-1).Z12", "A"),
    _c("18 FZG Test A10-166-120 Stage 10 (ISO 14635-2)", "18 FZG Test A10-166-120 Stage 10 (ISO 14635-2).Z12", "A"),
    _c("19 Helical (EV S1)", "19 Helical (EV S1).Z12", "A"),
    _c("20 Helical (EV S2)", "20 Helical (EV S2).Z12", "A"),
    _c("21 Helical (Waviness Simulation Hobbing)", "21 Helical (Waviness Simulation Hobbing).Z12", "A"),
    _c("FZG Test A-24_9-120 Stage12 (DIN3990-4)", "FZG Test A-24_9-120 Stage12 (DIN3990-4).Z12", "A"),
    _c("FZG Test A-8_3-90 Stage12 (DIN3990-4)", "FZG Test A-8_3-90 Stage12 (DIN3990-4).Z12", "A"),
    _c("FZG Test A10-16_6-120 Stage12 (DIN3990-4)", "FZG Test A10-16_6-120 Stage12 (DIN3990-4).Z12", "A"),
    _c("z1z2_V0_ReferenceVariant", "z1z2_V0_ReferenceVariant.Z12", "A"),
    _c("z3z4_calc_var1", "z3z4_calc_var1.Z12", "A"),
    _c("z3z4_calc_var2", "z3z4_calc_var2.Z12", "A"),
    _c("z3z4_calc_var3", "z3z4_calc_var3.Z12", "A"),
    _c("z3z4_V0_ReferenceVariant", "z3z4_V0_ReferenceVariant.Z12", "A"),
    _c("z5z6_calc_var1", "z5z6_calc_var1.Z12", "A"),
    _c("z5z6_calc_var2", "z5z6_calc_var2.Z12", "A"),
    _c("z5z6_calc_var3", "z5z6_calc_var3.Z12", "A"),
    # ---- Tier B ----
    _c("01a Spur (Topological Modification)", "01a Spur (Topological Modification).Z12", "B"),
    _c("01b Spur (Elliptic root)", "01b Spur (Elliptic root).Z12", "B"),
    _c("01c Spur (Measured Deviation)", "01c Spur (Measured Deviation).Z12", "B"),
    _c("01d Spur (Script)", "01d Spur (Script).Z12", "B"),
    _c("14 Spur Sintered (Bending SN Curve From File)", "14 Spur Sintered (Bending SN Curve From File).Z12", "B"),
    _c("16 Helical (Time Series to LDD)", "16 Helical (Time Series to LDD).Z12", "B"),
    _c("06 Helical (DIN 3990)", "06 Helical (DIN 3990).Z12", "B"),
    _c("06a Helical With Shafts (DIN 3990)", "06a Helical With Shafts (DIN 3990).Z12", "B"),
    _c("z1z2_V1_MacroMicroOpt", "z1z2_V1_MacroMicroOpt.Z12", "B"),
    _c("z3z4_V1_MacroMicroOpt", "z3z4_V1_MacroMicroOpt.Z12", "B"),
    # ---- Variants of 01 (changes recorded in full) ----
    _v("hob", [["ZR[0].Tool.type", 0], *HOB09]),
    _v("hob_topping", [["ZR[0].Tool.type", 0], *HOB09, ["ZR[0].Tool.Hob.topping", True], ["ZR[0].Tool.Hob.rhofP0", 0.25]]),
    _v("hob_prot", [["ZR[0].Tool.type", 0], *HOB09, ["ZR[0].Tool.Hob.hprP0", 0.602619], ["ZR[0].Tool.Hob.alf_prP0", 0.20944]]),
    _v("shaper", [["ZR[0].Tool.type", 1], *SHAPER04]),
    _v("k0", [["ZR[0].KM.k", 0], ["ZR[1].KM.k", 0]],
      insert_after=[["ZR[0].KM.k", "ZR[0].KM.DMeff"], ["ZR[1].KM.k", "ZR[1].KM.DMeff"]]),
    _v("iso1995", [["RechSt.TolISO1328v1995", True]]),
    # Reference-profile edits are only honoured with DBID=19999 ("own input"; the kernel then relabels the profile as
    # 10400 "special profile"). With the DB id of the ISO 53 profile A (10010) the kernel reloads the database values
    # and silently ignores the file (verified: GetVar echoes 0.38, results identical to 01). rhoaP (rack root radius =
    # gear tip fillet) is echoed as 0 even for own-input profiles and is therefore not edited.
    _v("gear2C", [["ZR[1].Tool.RefProfile.DBID", 19999], ["ZR[1].Tool.RefProfile.name", "C 1.25 / 0.25 / 1.0"],
                  ["ZR[1].Tool.RefProfile.haP", 1], ["ZR[1].Tool.RefProfile.hfP", 1.25],
                  ["ZR[1].Tool.RefProfile.rhofP", 0.25]]),
    # YF tolerance state variants (::yf_min / ::yf_max) were dropped on purpose: RechSt.CalcYFWithToleff is not
    # stored in any official .Z12 archive, an inserted file key is ignored, SetVar is accepted but CalculateRetVal
    # resets it to 3 (min), and SaveFile does not persist it - the COM kernel is pinned to state 3 (see key_map.md).
]
REQUIRED_TIERS = {"A", "B"}  # official cases: a failure blocks the golden (variants are only skipped)

# ----------------------------------------------------------------------------------------------
# Variable whitelist (names really returned by GetVar on Z012; semantics in key_map.md)
# ----------------------------------------------------------------------------------------------
TOL_STATES = ("nul", "E", "i")
FLAG_KEYS = [
    "RechSt.RechenMethID", "RechSt.RechenMeth", "RechSt.RechenMethName", "RechSt.RechenMethSpez", "RechSt.MethodeBCD",
    "RechSt.CalcYFWithToleff", "RechSt.CalcWithMidTol", "RechSt.ZahnFoObsieger", "RechSt.TolISO1328v1995",
    "RechSt.isTolDIN3965v2023", "RechSt.TolDIN3962", "RechSt.TolMethode", "RechSt.TolWahl", "RechSt.GeometrieMeth",
    "RechSt.Konfig", "RechSt.ZahnTyp", "RechSt.asymmetric", "RechSt.VDI2737Calc", "RechSt.YSObsieger", "RechSt.Yfflag",
    "RechSt.roF_ISO2006version", "RechSt.DoNotLimitValuesForTolerance", "RechSt.KstMeth", "RechSt.OverloadCase",
    "RechSt.CRflag", "RechSt.KRflag", "RechSt.KTflag", "RechSt.ZLflag", "RechSt.ZVflag", "RechSt.ZRflag",
    "RechSt.ZWflag", "RechSt.ZXflag", "RechSt.XLflag", "RechSt.Ydrelflag", "RechSt.YRflag", "RechSt.YXflag",
    "RechSt.YBflag", "RechSt.YCHDflag", "RechSt.ZCHDflag",
    "ZS.AGMArech", "ZS.VDI.KFSt", "ZS.VDI.BeanspFall", "ZS.isPlastic", "ZS.ISOReliabilityF", "ZS.ISOReliabilityH",
    "ZS.lifeFactor", "ZS.AnzRad", "ZS.AnzPaar", "ZS.Oil.SchmierTypID", "ZS.Oil.SchmierungsArt",
    "Zst.KHaFlag", "Zst.KHbVariant", "Zst.KVFlag", "Zst.KgamVariant", "Zst.QvFlag", "Zst.KwbVariant",
    "RechSt.CalcMeth",
]
# Names requested by the GearPair reconciliation that are not Z012 variables (kept as None placeholders so that no
# consumer KeyErrors; the real key of each is listed in key_map.md, see REAL_KEY_OF).
PLACEHOLDER_KEYS = frozenset({
    "RechSt.CalcMeth", "ZS.LH", "ZS.Application", "ZP[0].dw", "ZP[0].v", "ZP[0].b",
    *[f"ZR[{i}].{k}" for i in (0, 1) for k in ("KM.q", "KM.qTol", "Tol.ffa")],
})
REAL_KEY_OF = {
    "RechSt.CalcMeth": "RechSt.RechenMethID / RechSt.RechenMeth / RechSt.RechenMethName / RechSt.MethodeBCD",
    "ZS.LH": "ZS.H (service life in h; no separate load spectrum life key on Z012)",
    "ZS.Application": "ZS.KA / ZS.KAH / ZS.KAF / ZS.KAP (no application key on Z012)",
    "ZP[0].dw": "ZPP[0].dw / ZPP[1].dw (working pitch diameter per gear)", "ZP[0].v": "ZS.v (pitch line velocity)",
    "ZP[0].b": "ZP[0].bMin (bMin) and ZR[i].b (facewidth per gear; ZP[0].b is not returned by GetVar)",
    "KM.q": "ZR[i].Tool.q", "KM.qTol": "ZR[i].Tool.qTol", "d.nul": "ZR[i].d (d.nul is only an alias)",
    "Tol.ffa": "ZR[i].Tol.ff (total profile error) / ZR[i].Tol.Ff",
    "ZPP[i].Flanke.ZE": "ZP[0].Flanke.ZE", "ZPP[i].Flanke.ZH": "ZP[0].Flanke.ZH",
    "ZPP[i].Flanke.Zbet": "ZP[0].Flanke.Zbet", "ZPP[i].Flanke.Zeps": "ZP[0].Flanke.Zeps",
    "ZPP[i].Flanke.sigH0": "ZP[0].Flanke.sigH0", "ZPP[i].Flanke.sigH": "ZP[0].Flanke.sigH",
    "ZPP[i].Flanke.ZNT": "ZR[i].Flanke.ZNT", "ZPP[i].Flanke.ZX": "ZR[i].Flanke.ZX",
    "ZPP[i].Fuss.Ybet": "ZP[0].Fuss.Ybet", "ZPP[i].Fuss.Yeps": "ZP[0].Fuss.Yeps",
    "ZS.mat[i].limf": "ZR[i].mat.limf", "ZS.mat[i].limh": "ZR[i].mat.limh", "ZS.mat[i].Rm": "ZR[i].mat.Rm",
    "ZS.mat[i].HV": "ZR[i].HardnessHV", "ZR[i].mat.HV": "ZR[i].HardnessHV",
    "ZR[i].dNa": "ZPP[i].dNa.nul", "ZR[i].dNf": "ZPP[i].dNf.nul (and ZR[i].dNf0.nul)",
    "ZR[i].san": "ZR[i].san.nul", "ZR[i].sFan": "ZR[i].sFan.nul", "ZR[i].efn": "ZR[i].efn.nul",
    "ZR[i].dFa": "ZR[i].dFa.nul", "ZR[i].Tool.Invol.*": "ZR[i].Tool.Involute.*",
}
INPUT_KEYS = [
    "ZS.Geo.mn", "ZS.Geo.mt", "ZS.Geo.beta", "ZS.Geo.alfn", "ZS.Pnominal", "ZS.KA", "ZS.KAH", "ZS.KAF",
    "ZS.KAP", "ZS.H", "ZS.LH", "ZS.Application", "ZS.ED", "ZS.Qv", "ZS.KVcalc", "ZS.KVmax", "ZS.KHbmax", "ZS.Kgam",
    "ZS.KHbAnnexEMethod", "ZS.v",
    "ZS.Yst", "ZS.Yst_input", "ZS.SSi_fix.Flanke", "ZS.SSi_fix.Fuss", "ZS.SSi_fix.SFF", "ZS.SSi_fix.Slam",
    "ZS.SSi_fix.FrInt", "ZS.SSi_fix.VerschleissSch", "ZS.Oil.nu40", "ZS.Oil.nu100", "ZS.Oil.theOil", "ZS.Oil.alfa",
    "ZS.Pdocument", "ZS.theUmg", "ZS.GetriebeBA", "ZS.LK.Name", "ZS.NurGeometrie",
] + [f"ZR[{i}].{k}" for i in (0, 1) for k in (
    "z", "d", "d.nul", "x.nul", "x.E", "x.i", "x_YF", "b", "sr", "Vqual", "Rqual", "KM.k", "KM.q", "KM.qTol",
    "KM.DMeff", "KM.sn.nul", "di", "dB", "kXmn",
    "Fuss.Kwb", "Fuss.Kwb_nominal", "AngleFaseb", "Faseb", "Schrage", "clockwise", "As_is_input",
    "As.nul", "As.E", "As.i", "Ada.nul", "Ada.E", "Ada.i", "Adf.nul", "Adf.E", "Adf.i", "Tnominal", "nnominal", "H", "n",
    "RAF", "RAH", "RZF", "RZH", "HardnessHV", "HardnessHRC", "HardnessHB",
    "Tool.type", "Tool.q", "Tool.qTol", "Tool.finishing", "Tool.pr", "Tool.TsnV",
    "Tool.RefProfile.DBID", "Tool.RefProfile.name", "Tool.RefProfile.haP", "Tool.RefProfile.hfP",
    "Tool.RefProfile.rhofP", "Tool.RefProfile.rhoaP", "Tool.RefProfile.hprP", "Tool.RefProfile.alf_prP",
    "Tool.RefProfile.hFaP", "Tool.RefProfile.alf_KP", "Tool.RefProfile.topping",
    "Tool.Involute.haP", "Tool.Involute.hfP", "Tool.Involute.rhofP", "Tool.Involute.rhoaP", "Tool.Involute.hprP",
    "Tool.Involute.alf_prP", "Tool.Involute.straightPr", "Tool.Involute.hFaP", "Tool.Involute.alf_KP",
    "Tool.Involute.input", "Tool.Involute.inputFM",
    "Tool.Hob.DBID", "Tool.Hob.mn", "Tool.Hob.alf_n", "Tool.Hob.haP0", "Tool.Hob.hfP0", "Tool.Hob.rhoaP0",
    "Tool.Hob.rhofP0", "Tool.Hob.hprP0", "Tool.Hob.alf_prP0", "Tool.Hob.hFfP0", "Tool.Hob.alf_KP0", "Tool.Hob.sP0",
    "Tool.Hob.topping",
    "Tool.PinionCutter.mn", "Tool.PinionCutter.alf_n", "Tool.PinionCutter.beta", "Tool.PinionCutter.automatic",
    "Tool.PinionCutter.z0", "Tool.PinionCutter.x0", "Tool.PinionCutter.haP0", "Tool.PinionCutter.hfP0",
    "Tool.PinionCutter.rhoaP0", "Tool.PinionCutter.rhofP0", "Tool.PinionCutter.formOfTip",
    "Tool.PinionCutter.champfer", "Tool.PinionCutter.angle", "Tool.PinionCutter.hprP0", "Tool.PinionCutter.alf_prP0",
    "Tool.PinionCutter.topping",
    "mat.bez", "mat.DBID", "mat.E", "mat.Rm", "mat.Rp", "mat.limf", "mat.limh", "mat.ny", "mat.rho", "mat.rzf",
    "mat.rzh", "mat.isoclass", "mat.typ", "mat.behandlung", "mat.haerte",
)]
GEOMETRY_KEYS = [
    "ZP[0].a", "ZP[0].ad", "ZP[0].alfwt", "ZP[0].Ft", "ZP[0].w", "ZP[0].bMin", "ZP[0].b", "ZP[0].dw", "ZP[0].v",
    "ZP[0].Ceff",
    "ZP[0].Eps.a", "ZP[0].Eps.b", "ZP[0].Eps.G", "ZP[0].Eps.aEffE", "ZP[0].Eps.aEffI", "ZP[0].Eps.gEffE", "ZP[0].Eps.gEffI",
    "ZP[0].L.nul", "ZP[0].L.E", "ZP[0].L.i", "ZP[0].L.m",
    "ZP[0].Aa.nul", "ZP[0].Aa.E", "ZP[0].Aa.i", "ZP[0].Aa.m",
    "ZP[0].AxeTol.bISO", "ZP[0].AxeTol.fsbetISO", "ZP[0].AxeTol.fsdelISO", "ZP[0].AxeTol.Fb",
    "ZS.jt.E", "ZS.jt.i", "ZS.Geo.pt", "ZS.Geo.pbt", "ZS.Geo.pet",
] + [f"ZR[{i}].{k}" for i in (0, 1) for k in (
    "d", "zn", *[f"da.{s}" for s in TOL_STATES], *[f"df.{s}" for s in TOL_STATES], *[f"dFa.{s}" for s in TOL_STATES],
    *[f"dNf0.{s}" for s in TOL_STATES], *[f"dNa.{s}" for s in TOL_STATES], *[f"x.{s}" for s in TOL_STATES],
    *[f"san.{s}" for s in TOL_STATES], *[f"sFan.{s}" for s in TOL_STATES], *[f"efn.{s}" for s in TOL_STATES],
    "l_FaFf.nul", "da_Mod_Tool.E", "da_Mod_Tool.i", "x_PM.E", "x_PM.i", "Tool.Aufmass.E", "Tool.Aufmass.i",
    "KM.k", "KM.sn.nul", "KM.sn.E", "KM.sn.i", "KM.Wk.nul", "KM.Wk.E", "KM.Wk.i", "KM.MdK.nul", "KM.MdK.E",
    "KM.MdK.i", "KM.MrK.nul", "KM.MrK.E", "KM.MrK.i",
)] + [f"ZPP[{i}].{k}" for i in (0, 1) for k in (
    "dw", "jn", "jt", "jta", "dNf.nul", "dNf.E", "dNf.i", "dNa.nul", "dNa.E", "dNa.i", "d_B.nul", "d_B.E",
    "d_B.i", "d_D.nul", "d_D.E", "d_D.i", "eps.nul", "eps.E", "eps.i", "c.nul", "c.E", "c.i", "Fa.Fnorm", "Fa.Fr",
    "vga", "lFl",
)]
K_KEYS = [
    "ZS.KVcalc", "ZS.KVmax", "ZS.KVmaxUsed", "ZS.KHbmax", "ZS.Kgam", "ZS.FEM.km",
    "ZP[0].KV.KV", "ZP[0].KV.CR", "ZP[0].KV.CBS", "ZP[0].KV.CM", "ZP[0].KV.EEst", "ZP[0].KV.cStr", "ZP[0].KV.cThe",
    "ZP[0].KV.cg", "ZP[0].KV.cgbet", "ZP[0].KV.mRed", "ZP[0].KV.n", "ZP[0].KV.nE1", "ZP[0].KV.ya", "ZP[0].KV.yf",
    "ZP[0].KV.yp", "ZP[0].KHb", "ZP[0].KHb_nominal", "ZP[0].KHb_PC", "ZP[0].KHa", "ZP[0].KFb", "ZP[0].KFa",
    "ZP[0].KBb", "ZP[0].KBa", "ZP[0].KAeqMAX_ISO6336_6_A2",
    *[f"ZP[0].KHdat.{k}" for k in (
        "fma", "fsh", "fsh00", "Fbx", "Fby", "B1", "B2", "dsh", "yb", "l", "S", "Stutzwirku", "PinionPosition",
        "LageDesT", "FlankenLin", "Belastung", "FaktorK", "fHb_annexE", "fma_annexE", "fHb5", "KHb0_GOST")],
    "ZPP[0].Kga", "ZPP[0].Kgf", "ZPP[1].Kga", "ZPP[1].Kgf",
    "ZP[0].ThetaM", "ZP[0].bv", "ZP[0].my", "ZP[0].dampingRatio",
] + [f"ZR[{i}].{k}" for i in (0, 1) for k in ("KopfKant", "kXmn")]
Z_KEYS = (
    [
        "ZP[0].Flanke.ZE", "ZP[0].Flanke.ZH", "ZP[0].Flanke.Zbet", "ZP[0].Flanke.Zeps", "ZP[0].Flanke.sigH0",
        "ZP[0].Flanke.sigH", "ZP[0].Fuss.ZFFmeth", "ZP[0].sigH_ISO13691",
    ] + [f"ZPP[{i}].Flanke.{k}" for i in (0, 1) for k in (
        "ZBD", "ZCHD", "ZL", "ZR", "ZV", "ZW", "SEHT", "sigHBD", "sigHP", "kWRating")]
    + [f"ZR[{i}].Flanke.{k}" for i in (0, 1) for k in ("ZNT", "ZX")]
)
Y_KEYS = (
    [
        "ZP[0].Fuss.YDT", "ZP[0].Fuss.Ybet", "ZP[0].Fuss.Yeps", "ZP[0].Fuss.feps", "ZP[0].Fuss.YepsSteel", "ZS.Yst",
        "ZS.RelFuss.betaAGMA",
    ] + [f"ZPP[{i}].Fuss.{k}" for i in (0, 1) for k in (
        "YC", "YF", "YS", "YSalfa", "Ydrel", "sigFP", "sigF", "sigF0", "b", "d_sFn", "hF", "roF", "sFn",
        "d_en", "den_YF", "WoehlerModifFactor")]
    + [f"ZPP[{i}].{k}" for i in (0, 1) for k in ("zetaa", "zetaf", "zetam")]
    + [f"ZR[{i}].{k}" for i in (0, 1) for k in (
        "YT", "x_YF", "Fuss.YB", "Fuss.YCHD", "Fuss.YDS", "Fuss.YNT", "Fuss.YR", "Fuss.YX", "Fuss.Yf", "Fuss.Yg",
        "Fuss.Kwb2", "Fuss.f_L", "Fuss.f_R", "Fuss.preStress", "mat.yw")]
)
RESULT_KEYS = [
    "ZP[0].FBT.SB", "ZP[0].FIT.SSint", "ZP[0].MP_ISO.Slam", "ZP[0].MP_ISOnom.SlamB", "ZP[0].KSt.faSi", "ZP[0].Schn.Sdel",
    "ZS.SSi.Flanke", "ZS.SSi.Fuss", "ZS.SSi.SFF", "ZS.SSi.Slam", "ZS.Hatt", "ZS.HRelmin", "ZS.HRelminFlank",
    "ZS.HRelminRoot", "ZS.Woehler00",
] + [f"ZPP[{i}].{k}" for i in (0, 1) for k in (
    "Flanke.SH", "Flanke.SHw", "Flanke.SEHT", "Flanke.sigHBD", "Flanke.sigHP", "Flanke.kWRating", "Fuss.SF",
    "Fuss.SFnorm", "Fuss.kWRating", "Fuss.sigFP", "sigF_ISO13691")]
TOLERANCE_KEYS = ["ZF.dTol", "ZF.snTol"] + [f"ZR[{i}].{k}" for i in (0, 1) for k in (
    "RAF", "RAH", "RZF", "RZH", "ZDTolName", "TolerancesOwnInput", "NLVorgabe",
    *[f"Tol.{t}" for t in ("Fp", "Fb", "Ff", "Fr", "fHa", "fHb", "fp", "fpe", "fu", "ffa", "Fi1", "Fi2", "ff", "ffb",
                            "fi1", "fi2", "Fpz8", "Rs")])]
GROUPS = ("inputs", "geometry", "k", "z", "y", "results", "tolerances")
WHITELIST: dict[str, list[str]] = {
    "inputs": INPUT_KEYS, "geometry": GEOMETRY_KEYS, "k": K_KEYS, "z": Z_KEYS, "y": Y_KEYS,
    "results": RESULT_KEYS, "tolerances": TOLERANCE_KEYS,
}
# Every whitelisted key is stored in every case (None when GetVar returns nothing) - lead ruling 2026-11-30: the
# reconciliation feeds on these keys and must not hit a missing key.
assert all(any(k in g for g in WHITELIST.values()) or k in FLAG_KEYS for k in PLACEHOLDER_KEYS), \
    "placeholder keys must be whitelisted"
FILE_FALLBACK_GROUPS = {"inputs"}  # input state is authoritative in the archive when GetVar returns nothing
# GetVar probes outside the report variable list (KM / measurements / input keys) - used by --discover only.
EXTRA_DISCOVERY_KEYS = sorted({k for g in WHITELIST.values() for k in g} | set(FLAG_KEYS))

# Short semantics for key_map.md (exact key or dotted suffix match).
SEMANTICS: dict[str, str] = {
    "ZS.Geo.mn": "normal module mn (input)", "ZS.Geo.mt": "transverse module mt", "ZS.Geo.beta": "helix angle beta (rad)",
    "ZS.Geo.alfn": "normal pressure angle alfn (rad)",
    "ZS.Geo.pt": "reference pitch pt", "ZS.Geo.pbt": "base pitch pbt", "ZS.Geo.pet": "transverse pitch on contact path",
    "ZS.Pnominal": "nominal power P (kW)", "ZS.KA": "application factor KA", "ZS.KAH": "KA flank", "ZS.KAF": "KA root",
    "ZS.KAP": "KA scuffing", "ZS.H": "required service life H (h)", "ZS.ED": "duty cycle ED (%)", "ZS.Qv": "quality (DIN)",
    "ZS.KVcalc": "KV calculation switch", "ZS.KVmax": "KV limit", "ZS.KHbmax": "KHb limit", "ZS.Kgam": "Kgamma",
    "ZS.KHbAnnexEMethod": "KHb annex E method", "ZS.Yst_input": "YST source (2 = 2.0)",
    "ZS.SSi_fix.Flanke": "required SHmin", "ZS.SSi_fix.Fuss": "required SFmin", "ZS.SSi_fix.SFF": "required SFFmin",
    "ZS.SSi_fix.Slam": "required Slambda min", "ZS.SSi_fix.FrInt": "required SintS",
    "ZS.SSi_fix.VerschleissSch": "required wear safety",
    "ZS.Oil.nu40": "oil viscosity nu40", "ZS.Oil.nu100": "oil viscosity nu100", "ZS.Oil.theOil": "oil temperature",
    "ZS.Oil.alfa": "oil pressure-viscosity coefficient", "ZS.Pdocument": "documented power P (kW)",
    "ZS.theUmg": "circumferential speed unit", "ZS.GetriebeBA": "gearbox type code", "ZS.LK.Name": "load spectrum name",
    "ZS.NurGeometrie": "geometry only (0 = full strength calculation)", "ZS.v": "pitch line velocity v (m/s)",
    "ZS.LH": "requested name, not a Z012 key (use ZS.H)",
    "ZS.Application": "requested name, not a Z012 key (use ZS.KA / ZS.KAH / ZS.KAF / ZS.KAP)",
    "z": "number of teeth", "x.nul": "profile shift x (nominal)", "b": "facewidth b", "sr": "facewidth ratio b2/b1 (input)",
    "Vqual": "ISO quality grade", "Rqual": "DIN quality grade", "KM.k": "span teeth count k (0 = automatic)",
    "KM.DMeff": "effective diameter for k (0 = auto)", "KM.sn.nul": "normal tooth thickness sn (nominal, input)",
    "KM.q": "requested name, not a Z012 key (use Tool.q)", "KM.qTol": "requested name, not a Z012 key (use Tool.qTol)",
    "d.nul": "reference diameter d (nominal; alias of ZR[i].d)",
    "HardnessHV": "surface hardness HV", "HardnessHRC": "surface hardness HRC", "HardnessHB": "surface hardness HB",
    "di": "bore diameter di", "dB": "hub diameter dB", "kXmn": "tip alteration k*mn", "RZF": "root roughness RzF",
    "RZH": "flank roughness RzH", "RAF": "root roughness RaF", "RAH": "flank roughness RaH",
    "Fuss.Kwb": "rim factor Kwb (1 = solid)", "Fuss.Kwb_nominal": "Kwb nominal", "Fuss.Kwb2": "Kwb (2nd)",
    "AngleFaseb": "helix angle at root (deg)", "Faseb": "root helix angle", "Schrage": "lead angle modification",
    "clockwise": "direction of rotation", "As_is_input": "tip allowance is user input", "As.nul": "tip allowance Ada*mn (nominal)",
    "As.E": "Ada upper", "As.i": "Ada lower", "Ada.nul": "tip diameter allowance Ada (nominal)", "Ada.E": "Ada upper",
    "Ada.i": "Ada lower", "Adf.nul": "root diameter allowance Adf (nominal)", "Adf.E": "Adf upper", "Adf.i": "Adf lower",
    "Tnominal": "nominal torque T (Nm)", "nnominal": "nominal speed n (1/min)", "H": "life per gear (h)", "n": "speed (1/min)",
    "Tool.type": "tool type 0=hob 1=shaper 2=rack", "Tool.q": "manufacturing quality q", "Tool.qTol": "tool tolerance quality",
    "Tool.finishing": "finishing cut (true = final cut by this tool)", "Tool.pr": "rack protuberance",
    "Tool.TsnV": "tooth thickness allowance Tsn", "mat.bez": "material name", "mat.DBID": "material DB id",
    "mat.E": "Young's modulus E", "mat.Rm": "Rm", "mat.Rp": "Rp0.2", "mat.limf": "sigma_Flim", "mat.limh": "sigma_Hlim",
    "mat.ny": "Poisson ratio", "mat.rho": "density", "mat.rzf": "Rz root (material)", "mat.rzh": "Rz flank (material)",
    "mat.isoclass": "ISO material class (1 ML 2 MQ 3 ME)", "mat.typ": "material type code", "mat.behandlung": "heat treatment code",
    "mat.haerte": "surface hardness", "mat.yw": "Y_W (material)", "Tool.RefProfile.haP": "rack h*aP", "Tool.RefProfile.hfP": "rack h*fP",
    "Tool.RefProfile.rhofP": "rack rho*fP", "Tool.RefProfile.rhoaP": "rack rho*aP", "Tool.RefProfile.hprP": "rack protuberance hprP",
    "Tool.RefProfile.alf_prP": "rack protuberance angle (rad)", "Tool.RefProfile.topping": "rack topping",
    "Tool.RefProfile.DBID": "rack profile DB id", "Tool.RefProfile.name": "rack profile name",
    "Tool.RefProfile.hFaP": "rack hFaP", "Tool.RefProfile.alf_KP": "rack alpha_KP",
    "Tool.Hob.haP0": "hob h*aP0", "Tool.Hob.hfP0": "hob h*fP0", "Tool.Hob.rhoaP0": "hob tip radius rho*aP0",
    "Tool.Hob.rhofP0": "hob root radius rho*fP0", "Tool.Hob.hprP0": "hob protuberance hprP0", "Tool.Hob.alf_prP0": "hob protuberance angle (rad)",
    "Tool.Hob.topping": "hob topping", "Tool.Hob.sP0": "hob space width sP0", "Tool.Hob.mn": "hob module",
    "Tool.Hob.alf_n": "hob pressure angle (rad)", "Tool.Hob.hFfP0": "hob hFfP0", "Tool.Hob.alf_KP0": "hob alpha_KP0",
    "Tool.PinionCutter.z0": "cutter teeth z0", "Tool.PinionCutter.x0": "cutter profile shift x0",
    "Tool.PinionCutter.haP0": "cutter h*aP0", "Tool.PinionCutter.hfP0": "cutter h*fP0", "Tool.PinionCutter.rhoaP0": "cutter tip radius",
    "Tool.PinionCutter.rhofP0": "cutter root radius", "Tool.PinionCutter.formOfTip": "cutter tip form code",
    "Tool.PinionCutter.champfer": "cutter chamfer", "Tool.PinionCutter.angle": "cutter chamfer angle (rad)",
    "Tool.PinionCutter.topping": "cutter topping", "Tool.PinionCutter.automatic": "cutter data automatic",
    "Tool.PinionCutter.mn": "cutter module", "Tool.PinionCutter.alf_n": "cutter pressure angle (rad)", "Tool.PinionCutter.beta": "cutter helix angle (rad)",
    "Tool.Hob.DBID": "hob DB id", "Tool.Involute.haP": "ground (involute) profile h*aP", "Tool.Involute.hfP": "ground profile h*fP",
    "Tool.Involute.rhofP": "ground profile rho*fP", "Tool.Involute.rhoaP": "ground profile rho*aP", "Tool.Involute.hprP": "ground profile protuberance hprP",
    "Tool.Involute.alf_prP": "ground profile protuberance angle (rad)", "Tool.Involute.straightPr": "ground profile straight protuberance",
    "Tool.Involute.hFaP": "ground profile hFaP", "Tool.Involute.alf_KP": "ground profile alpha_KP", "Tool.Involute.input": "ground profile input mode",
    "Tool.Involute.inputFM": "ground profile input mode FM", "Tool.Aufmass.E": "grinding allowance upper", "Tool.Aufmass.i": "grinding allowance lower",
    "ZP[0].a": "center distance a", "ZP[0].ad": "reference center distance ad", "ZP[0].alfwt": "working pressure angle alfa_wt (rad)",
    "ZP[0].b": "requested name, not returned by Z012 (use ZP[0].bMin / ZR[i].b)", "ZP[0].dw": "requested name, not a Z012 key (use ZPP[i].dw)",
    "ZP[0].v": "requested name, not a Z012 key (use ZS.v)",
    "RechSt.CalcMeth": "requested name, not a Z012 key (use RechSt.RechenMethID / RechenMeth / MethodeBCD)",
    "ZP[0].Ft": "circumferential force Ft (N)", "ZP[0].w": "line load w (N/mm)",
    "ZP[0].bMin": "min facewidth bMin", "ZP[0].Ceff": "effective clearance Ceff", "ZP[0].Eps.a": "eps_alpha",
    "ZP[0].Eps.b": "eps_beta", "ZP[0].Eps.G": "eps_gamma", "ZP[0].Eps.aEffE": "eps_alpha effective (upper)",
    "ZP[0].Eps.aEffI": "eps_alpha effective (lower)", "ZP[0].Eps.gEffE": "g_alpha effective (upper)", "ZP[0].Eps.gEffI": "g_alpha effective (lower)",
    "ZP[0].L.nul": "min contact line length Lmin", "ZP[0].L.E": "Lmin upper", "ZP[0].L.i": "Lmin lower", "ZP[0].L.m": "Lmin mean",
    "ZP[0].Aa.nul": "center distance allowance (nominal)", "ZP[0].Aa.E": "a upper allowance", "ZP[0].Aa.i": "a lower allowance",
    "ZP[0].Aa.m": "a mean allowance", "ZP[0].AxeTol.bISO": "axis tolerance b (ISO)", "ZP[0].AxeTol.fsbetISO": "fs_beta ISO",
    "ZP[0].AxeTol.fsdelISO": "fs_delta ISO", "ZP[0].AxeTol.Fb": "F_beta (axis)", "ZS.jt.E": "jt upper allowance", "ZS.jt.i": "jt lower allowance",
    "d": "reference diameter d", "zn": "virtual teeth zn", "da.nul": "tip diameter da (nominal)", "da.E": "da upper", "da.i": "da lower",
    "df.nul": "root diameter df (nominal)", "df.E": "df upper", "df.i": "df lower", "dFa.nul": "tip form diameter dFa",
    "dFa.E": "dFa upper", "dFa.i": "dFa lower", "dNf0.nul": "active root diameter dNf", "dNf0.E": "dNf upper", "dNf0.i": "dNf lower",
    "dNa.nul": "active tip diameter dNa", "dNa.E": "dNa upper", "dNa.i": "dNa lower", "x.E": "profile shift xE (max tolerance)",
    "x.i": "profile shift xE (min tolerance)", "san.nul": "tip tooth thickness san", "san.E": "san upper", "san.i": "san lower",
    "sFan.nul": "tip form tooth thickness sFan", "sFan.E": "sFan upper", "sFan.i": "sFan lower", "efn.nul": "root space width efn",
    "efn.E": "efn upper", "efn.i": "efn lower", "l_FaFf.nul": "involute length l_dFa-l_dFf", "da_Mod_Tool.E": "da with modification (upper)",
    "da_Mod_Tool.i": "da with modification (lower)", "x_PM.E": "x_PM upper", "x_PM.i": "x_PM lower",
    "KM.sn.E": "sn upper", "KM.sn.i": "sn lower", "KM.Wk.nul": "base tangent length Wk (nominal)", "KM.Wk.E": "Wk upper",
    "KM.Wk.i": "Wk lower", "KM.MdK.nul": "measurement over balls MdK (nominal)", "KM.MdK.E": "MdK upper", "KM.MdK.i": "MdK lower",
    "KM.MrK.nul": "measurement over pins MrK (nominal)", "KM.MrK.E": "MrK upper", "KM.MrK.i": "MrK lower",
    "dw": "working pitch diameter dw", "jn": "normal backlash jn", "jt": "transverse backlash jt", "jta": "working transverse backlash jta",
    "ZPP[0].dNf.nul": "active root diameter dNf (gear 1)", "ZPP[1].dNf.nul": "active root diameter dNf (gear 2)",
    "ZPP[0].dNa.nul": "active tip diameter dNa (gear 1)", "ZPP[1].dNa.nul": "active tip diameter dNa (gear 2)",
    "d_B.nul": "diameter of single contact point B", "d_D.nul": "diameter of single contact point D", "eps.nul": "addendum contact ratio eps",
    "c.nul": "clearance c", "Fa.Fnorm": "normal force Fnorm", "Fa.Fr": "radial force Fr", "vga": "max sliding velocity at tip",
    "lFl": "contact line length", "ZP[0].KV.KV": "KV", "ZP[0].KV.CR": "CR (gear blank factor)", "ZP[0].KV.CBS": "CB (basic rack factor)",
    "ZP[0].KV.CM": "CM (correction factor)", "ZP[0].KV.EEst": "E/Est", "ZP[0].KV.cg": "c_gamma_alpha (N/mm/um)",
    "ZP[0].KV.cgbet": "c_gamma_beta (N/mm/um)", "ZP[0].KV.cStr": "c' single stiffness c_prime (N/mm/um; RTF 5.2 'Contact stiffness [c_prime]')", "ZP[0].KV.cThe": "c'th theoretical single stiffness (N/mm/um)",
    "ZP[0].KV.mRed": "reduced mass mRed (kg/mm)", "ZP[0].KV.n": "N resonance ratio", "ZP[0].KV.nE1": "nE1 resonance speed (1/min)",
    "ZP[0].KV.ya": "running-in y_alpha", "ZP[0].KV.yf": "running-in yf", "ZP[0].KV.yp": "running-in yp",
    "ZP[0].KHb": "KH_beta", "ZP[0].KHb_nominal": "KH_beta nominal", "ZP[0].KHb_PC": "KH_beta (PC)",
    "ZP[0].KHa": "KH_alpha", "ZP[0].KFb": "KF_beta", "ZP[0].KFa": "KF_alpha", "ZP[0].KBb": "KB_beta", "ZP[0].KBa": "KB_alpha",
    "ZP[0].KAeqMAX_ISO6336_6_A2": "KAeq max (ISO 6336-6 A2)", "ZP[0].KHdat.fma": "fm_alpha", "ZP[0].KHdat.fsh": "fsh",
    "ZP[0].KHdat.fsh00": "fsh (B1=1)", "ZP[0].KHdat.Fbx": "F_betax", "ZP[0].KHdat.Fby": "F_betay", "ZP[0].KHdat.B1": "B1",
    "ZP[0].KHdat.B2": "B2", "ZP[0].KHdat.dsh": "dsh", "ZP[0].KHdat.yb": "y_beta", "ZP[0].KHdat.l": "l bearing distance",
    "ZP[0].KHdat.S": "s distance", "ZP[0].KHdat.Stutzwirku": "stiffening (Stuetzwirkung)", "ZP[0].KHdat.PinionPosition": "pinion position",
    "ZP[0].KHdat.LageDesT": "load position", "ZP[0].KHdat.FlankenLin": "flank line modification (0 = none)", "ZP[0].KHdat.Belastung": "load type (Fig. 13)",
    "ZP[0].KHdat.FaktorK": "K'", "ZP[0].KHdat.fHb_annexE": "fHbeta annex E", "ZP[0].KHdat.fma_annexE": "fm_alpha annex E", "ZP[0].KHdat.fHb5": "fHbeta5",
    "ZP[0].ThetaM": "tooth mass temperature thetaM", "ZP[0].bv": "bv", "ZP[0].my": "my (damping)", "ZP[0].dampingRatio": "damping ratio",
    "ZS.KVmaxUsed": "KV max used", "ZS.FEM.km": "FEM km", "KopfKant": "tip corner factor", "Kga": "sliding factor tip", "Kgf": "sliding factor root",
    "ZP[0].Flanke.ZE": "ZE", "ZP[0].Flanke.ZH": "ZH", "ZP[0].Flanke.Zbet": "Z_beta", "ZP[0].Flanke.Zeps": "Z_epsilon",
    "ZP[0].Flanke.sigH0": "sigma_H0", "ZP[0].Flanke.sigH": "sigma_Hw", "ZP[0].Fuss.ZFFmeth": "ZFF method", "ZP[0].sigH_ISO13691": "sigma_H ISO 13691",
    "Flanke.ZBD": "ZB/ZD", "Flanke.ZCHD": "ZCHD", "Flanke.ZL": "ZL", "Flanke.ZR": "ZR", "Flanke.ZV": "ZV", "Flanke.ZW": "ZW",
    "Flanke.SEHT": "SEHT", "Flanke.SH": "SH (single contact)", "Flanke.SHw": "SHw (pitch circle)", "Flanke.sigHBD": "sigma_HB/HD",
    "Flanke.sigHP": "sigma_HP", "Flanke.kWRating": "transmittable power kW (flank)", "Flanke.ZNT": "ZNT", "Flanke.ZX": "ZX",
    "Fuss.YC": "YC", "Fuss.YF": "YF", "Fuss.YS": "YS", "Fuss.YSalfa": "YS_alpha", "Fuss.Ydrel": "Y_delta_relT", "Fuss.SF": "SF",
    "Fuss.SFnorm": "SFnorm (SF / SFmin)", "Fuss.sigFP": "sigma_FP", "Fuss.sigF": "sigma_F", "Fuss.sigF0": "sigma_F0", "Fuss.b": "beff (root)",
    "Fuss.d_sFn": "d_sFn", "Fuss.hF": "hFe", "Fuss.roF": "rho_F", "Fuss.sFn": "sFn", "Fuss.d_en": "den (load application)",
    "Fuss.den_YF": "den used for YF", "Fuss.kWRating": "transmittable power kW (root)", "ZP[0].Fuss.YDT": "YDT", "ZP[0].Fuss.Ybet": "Y_beta",
    "ZP[0].Fuss.Yeps": "Y_epsilon", "ZP[0].Fuss.feps": "f_eps", "ZP[0].Fuss.YepsSteel": "Y_eps steel", "ZS.Yst": "YST",
    "Fuss.YB": "YB (rim)", "Fuss.YCHD": "YJ (CHD)", "Fuss.YDS": "YDS", "Fuss.YNT": "YNT", "Fuss.YR": "Y_R_relT", "Fuss.YX": "YX",
    "Fuss.Yf": "Yf", "Fuss.Yg": "Yg", "YT": "YT", "x_YF": "profile shift used for YF", "Fuss.f_L": "f_L", "Fuss.f_R": "f_R",
    "Fuss.preStress": "preStress", "zetaa": "specific sliding tip", "zetaf": "specific sliding root", "zetam": "mean specific sliding",
    "ZP[0].FBT.SB": "SB flash temperature safety", "ZP[0].FIT.SSint": "SintS integral temperature safety", "ZP[0].MP_ISO.Slam": "Slambda micropitting",
    "ZP[0].MP_ISOnom.SlamB": "SlambdaB", "ZP[0].KSt.faSi": "faSi", "ZP[0].Schn.Sdel": "Sdel", "ZS.SSi.Flanke": "SHmin effective",
    "ZS.SSi.Fuss": "SFmin effective", "ZS.SSi.SFF": "SFFmin effective", "ZS.SSi.Slam": "Slambda min effective", "ZS.Hatt": "Hatt (h)",
    "ZS.HRelmin": "HRelmin", "ZS.HRelminFlank": "HRelmin flank", "ZS.HRelminRoot": "HRelmin root", "ZS.Woehler00": "Woehler exponent",
    "Tol.Fp": "Fp", "Tol.Fb": "Fb", "Tol.Ff": "Ff", "Tol.Fr": "Fr", "Tol.fHa": "fH_alpha", "Tol.fHb": "fH_beta", "Tol.fp": "fp",
    "Tol.fpe": "fp_eff", "Tol.Fi1": "Fi1", "Tol.Fi2": "Fi2", "Tol.ff": "ff", "Tol.ffb": "ff_beta", "Tol.fi1": "fi1", "Tol.fi2": "fi2",
    "Tol.Fpz8": "Fpz (8)", "Tol.Rs": "Rs", "Tol.fu": "fu (pitch error)", "Tol.ffa": "requested name, not a Z012 key (use Tol.ff / Tol.Ff)",
    "ZF.dTol": "tooth thickness tolerance dTol", "ZF.snTol": "sn tolerance",
    "ZDTolName": "tolerance standard name", "TolerancesOwnInput": "own tolerance input", "NLVorgabe": "NL given",
    "RechSt.RechenMethID": "calculation method id (10029 = ISO 6336 method B)", "RechSt.RechenMeth": "calculation method",
    "RechSt.RechenMethName": "calculation method name", "RechSt.RechenMethSpez": "method speciality", "RechSt.MethodeBCD": "method B/C/D",
    "RechSt.CalcYFWithToleff": "YF tolerance state 0 nominal / 1 mean / 2 max / 3 min", "RechSt.CalcWithMidTol": "calculate with mid tolerances",
    "RechSt.TolISO1328v1995": "ISO 1328 (1995) tolerances", "RechSt.isTolDIN3965v2023": "DIN 3965 (2023) tolerances",
    "RechSt.TolDIN3962": "DIN 3962 tolerances", "RechSt.TolMethode": "tolerance method", "RechSt.TolWahl": "tolerance selection",
    "RechSt.ZahnFoObsieger": "root calculation override", "RechSt.GeometrieMeth": "geometry method", "RechSt.Konfig": "configuration",
    "RechSt.ZahnTyp": "gear type", "RechSt.asymmetric": "asymmetric teeth", "RechSt.VDI2737Calc": "VDI 2737 (internal) calculation",
    "RechSt.YSObsieger": "YS override", "RechSt.Yfflag": "Yf flag", "RechSt.roF_ISO2006version": "roF ISO 2006 version",
    "RechSt.DoNotLimitValuesForTolerance": "do not limit values for tolerance", "RechSt.KstMeth": "Kst method",
    "RechSt.OverloadCase": "overload case", "ZS.AGMArech": "AGMA calculation", "ZS.VDI.KFSt": "VDI KFSt", "ZS.VDI.BeanspFall": "VDI load case",
    "ZS.isPlastic": "plastic material", "ZS.ISOReliabilityF": "reliability root (%)", "ZS.ISOReliabilityH": "reliability flank (%)",
    "ZS.lifeFactor": "life factor method", "ZS.AnzRad": "number of gears", "ZS.AnzPaar": "number of pairs",
    "ZS.Oil.SchmierTypID": "lubricant type id", "ZS.Oil.SchmierungsArt": "lubrication type",
    "Zst.KHaFlag": "KHa variant flag", "Zst.KHbVariant": "KHb variant", "Zst.KVFlag": "KV variant flag", "Zst.KgamVariant": "Kgam variant",
    "Zst.QvFlag": "Qv flag", "Zst.KwbVariant": "Kwb variant",
}


def _sem(k: str) -> str:
    if k in SEMANTICS:
        return SEMANTICS[k]
    parts = k.split(".")
    for n in (3, 2, 1):
        if len(parts) > n and ".".join(parts[-n:]) in SEMANTICS:
            return SEMANTICS[".".join(parts[-n:])]
    return ""


# ----------------------------------------------------------------------------------------------
# Z12 archive IO
# ----------------------------------------------------------------------------------------------
def read_z12(path: Path) -> str:
    return path.read_bytes().decode("utf-16")  # consumes the single BOM


def write_z12(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-16"))  # single BOM; a double BOM yields a silently empty module


def z12_dict(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for seg in text.split(SEP):
        seg = seg.strip()
        if "=" in seg:
            k, v = seg.split("=", 1)
            out[k.strip()] = v.strip()  # duplicated keys (tool block x2) carry identical values
    return out


def _fmt_val(val: object) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, float):
        return repr(val)
    return str(val)


def setkey(text: str, key: str, val: object, insert_after: str | None = None) -> str:
    """Replace every ``key=...`` occurrence (Z12 archives may carry the same key twice)."""
    pat = re.escape(key) + r"=([^¶\r\n]*)¶"
    text, n = re.subn(pat, lambda _m: f"{key}={_fmt_val(val)}{SEP}", text)
    if n >= 1:
        return text
    if insert_after:
        anchor = re.escape(insert_after) + r"=[^¶\r\n]*¶"
        text, m = re.subn(anchor, lambda mm: mm.group(0) + f"{key}={_fmt_val(val)}{SEP}", text)
        if m >= 1:
            return text
    raise KeyError(f"key {key!r} not found in archive (anchor {insert_after!r})")


def safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.()\-]+", "_", s).replace("::", "__")


def write_variant(base: Path, case: dict[str, Any], outdir: Path) -> tuple[Path, dict[str, str]]:
    """Apply the case edits; an unedited case is loaded from the official archive itself (a copy in another
    directory would lose the sidecar files it references by bare name, e.g. the W10 shaft files of '06a ...')."""
    text = read_z12(base)
    if not case["changes"]:
        return base, z12_dict(text)
    anchors = dict(case.get("insert_after", []))
    for key, val in case["changes"]:
        text = setkey(text, key, val, anchors.get(key))
    outdir.mkdir(parents=True, exist_ok=True)
    vpath = outdir / (safe_name(case["id"]) + ".Z12")
    write_z12(vpath, text)
    return vpath, z12_dict(text)


# ----------------------------------------------------------------------------------------------
# COM session (worker side)
# ----------------------------------------------------------------------------------------------
def _gv(ks, name: str) -> Any:  # noqa: ANN001
    """GetVar with full precision; None for missing / empty / error."""
    try:
        raw = ks.GetVar(name)
    except Exception:  # noqa: BLE001
        return None
    if raw is None:
        return None
    s = str(raw).rstrip(SEP).strip()
    if not s:
        return None
    try:
        f = float(s)
    except ValueError:
        low = s.lower()
        if low == "true":
            return True
        if low == "false":
            return False
        return s
    return int(f) if f.is_integer() and abs(f) < 1e15 else f


def _typed(s: str | None) -> Any:
    if s is None:
        return None
    t = s.strip()
    if not t:
        return None
    if t.lower() == "true":
        return True
    if t.lower() == "false":
        return False
    try:
        f = float(t)
    except ValueError:
        return t
    return int(f) if f.is_integer() and abs(f) < 1e15 else f


def worker(job_path: str) -> int:
    """Run one case in this (child) process and write job['out'] json."""
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    vpath = Path(job["variant"])
    res: dict[str, Any] = {"id": job["id"], "variant": str(vpath), "ok": False, "calc": False, "vars": {},
                           "expected_z": job["expected_z"], "timings": {}}
    ks = None

    def done() -> int:
        try:
            if ks is not None:
                ks.ReleaseModule()
        except Exception:  # noqa: BLE001
            pass
        res["timings"]["total"] = round(sum(v for v in res["timings"].values() if isinstance(v, float)), 2)
        out = Path(job["out"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        return 0 if res["ok"] else 1

    t0 = time.time()
    try:
        import win32com.client as client  # noqa: PLC0415

        ks = client.Dispatch(PROGID)
        ks.SetSilentMode(True)
        try:
            res["kisssoft_version"] = {"version": str(ks.GetKsoftVersion()), "patch": str(ks.GetKsoftPatchLevel()),
                                       "language": ks.GetLanguage()}
        except Exception:  # noqa: BLE001
            res["kisssoft_version"] = None
        ks.GetModule(MODULE, True)
        res["timings"]["dispatch"] = round(time.time() - t0, 2)
        t1 = time.time()
        ks.LoadFile(str(vpath))
        res["timings"]["load"] = round(time.time() - t1, 2)
        t1 = time.time()
        z0 = _gv(ks, "ZR[0].z")
        res["z0"] = z0
        exp = job["expected_z"]
        if z0 is None or exp is None or abs(float(z0) - float(exp)) > 1e-9:
            res["error"] = f"anchor check failed: ZR[0].z GetVar={z0!r}, archive={exp!r} (empty module?)"
            return done()
        ok = bool(ks.CalculateRetVal())
        res["timings"]["calc"] = round(time.time() - t1, 2)
        res["calc"] = ok
        try:
            res["message"] = str(ks.Message())
        except Exception:  # noqa: BLE001
            res["message"] = None
        t1 = time.time()
        for k in job["vars"]:
            res["vars"][k] = _gv(ks, k)
        res["timings"]["getvar"] = round(time.time() - t1, 2)
        res["ok"] = True
    except Exception as e:  # noqa: BLE001
        res["error"] = f"{type(e).__name__}: {e}"
    return done()


def com_processes() -> list[tuple[int, str]]:
    """[(pid, name)] of ``KISSsoftCOM*.exe`` only - never the user's ``KISSsoft.exe`` GUI."""
    try:
        cp = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    for row in csv.reader(io.StringIO(cp.stdout)):
        if len(row) >= 2 and row[0].lower().startswith(COM_EXE_PREFIX.lower()) and row[0].lower().endswith(".exe"):
            out.append((int(row[1]), row[0]))
    return out


def kill_com_leftovers(reason: str) -> list[int]:
    killed = []
    for pid, name in com_processes():
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, text=True, check=False, timeout=30)
        killed.append(pid)
        print(f"  ! terminated leftover {name} (pid {pid}) after {reason}", flush=True)
    return killed


def run_case(case: dict[str, Any], workdir: Path, names: list[str], timeout: float, vdir: Path) -> dict[str, Any]:
    vpath, fdict = write_variant(KS_EX / case["base"], case, vdir)
    jobs = workdir / "jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    stem = safe_name(case["id"])
    job = {"id": case["id"], "variant": str(vpath.resolve()), "expected_z": fdict.get("ZR[0].z"), "vars": names,
           "out": str((jobs / f"{stem}.json").resolve())}
    jpath = jobs / f"{stem}.job.json"
    jpath.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    t0 = time.time()
    try:
        cp = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", str(jpath)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
        if cp.returncode != 0 and not Path(job["out"]).exists():
            return {"id": case["id"], "ok": False, "calc": False, "error": f"worker exit {cp.returncode}: {cp.stderr[-600:]}",
                    "vars": {}, "timings": {}}
    except subprocess.TimeoutExpired:
        kill_com_leftovers(f"timeout {timeout:.0f}s in case {case['id']!r}")
        return {"id": case["id"], "ok": False, "calc": False, "error": f"timeout after {timeout:.0f}s", "vars": {},
                "timings": {}}
    res = json.loads(Path(job["out"]).read_text(encoding="utf-8"))
    res["wall"] = round(time.time() - t0, 1)
    return res


# ----------------------------------------------------------------------------------------------
# Harvest orchestration
# ----------------------------------------------------------------------------------------------
def load_var_names(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for v in data.values():
        if isinstance(v, (list, tuple)):
            names.update(v)
        elif isinstance(v, dict):
            names.update(v.keys())
    return sorted(names)


def repo_root(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    env = os.environ.get("PYFFALO_ROOT")
    return Path(env).resolve() if env else DEFAULT_REPO.resolve()


def pick(res: dict[str, Any], case: dict[str, Any], fdict: dict[str, str], repo: Path | None = None) -> dict[str, Any]:
    """Golden record of one case: GetVar values (+ archive fallback for inputs / flags).

    Every whitelisted key is present; a key GetVar does not deliver is stored as None (lead ruling 2026-11-30).
    """
    vars_ = res.get("vars", {})
    rec: dict[str, Any] = {"file": case["base"], "changes": case["changes"], "tier": case["tier"]}
    if case["changes"]:
        vpath = Path(res.get("variant") or "")
        if vpath.is_file() and repo is not None:
            try:
                vpath = vpath.resolve().relative_to(repo.resolve())
            except ValueError:
                pass
        rec["variant"] = vpath.as_posix()  # temp copy of the archive actually loaded (UTF-16, single BOM)
    if case.get("insert_after"):
        rec["insert_after"] = case["insert_after"]
    rec["calc"] = bool(res.get("calc"))
    if res.get("error"):
        rec["error"] = res["error"]
    inputs: dict[str, Any] = {}
    for k in WHITELIST["inputs"]:
        v = vars_.get(k)
        if v is None and k in fdict:
            v = _typed(fdict[k])
        inputs[k] = v
    for k, val in case["changes"]:  # what the harvester fed (e.g. KM.k=0 stays 0 even though GetVar echoes the auto k)
        if k in inputs:
            inputs[k] = _typed(str(val))
    rec["inputs"] = inputs
    expect: dict[str, Any] = {}
    for grp in GROUPS[1:]:
        expect[grp] = {k: vars_.get(k) for k in WHITELIST[grp]}
    rec["expect"] = expect
    flags: dict[str, Any] = {}
    for k in FLAG_KEYS:
        v = vars_.get(k)
        if v is None and k in fdict:
            v = _typed(fdict[k])
        flags[k] = v
    rec["flags"] = flags
    if not rec["calc"]:
        rec["tier_note"] = "CalculateRetVal returned False / case failed; results are stale or missing"
    else:
        note = tier_note(rec)
        if note:
            rec["tier_note"] = note
    return rec


def tier_note(rec: dict[str, Any]) -> str:
    fl = rec.get("flags", {})
    meth = fl.get("RechSt.RechenMethID")
    notes = []
    if meth is not None and int(meth) != ISO6336_METH_ID:
        notes.append(f"calculation method id {meth} ({fl.get('RechSt.RechenMethName')}) is not ISO 6336 method B ({ISO6336_METH_ID})")
    if str(fl.get("ZS.AGMArech", 0)) not in ("0", "False"):
        notes.append("AGMA calculation active (ZS.AGMArech != 0)")
    if fl.get("RechSt.TolISO1328v1995") is True:
        notes.append("tolerances per ISO 1328 (1995) instead of DIN 3962/3965 (2023)")
    if fl.get("RechSt.isTolDIN3965v2023") is False:
        notes.append("DIN 3965 (2023) tolerance switch off")
    if fl.get("RechSt.asymmetric") is True:
        notes.append("asymmetric gear teeth")
    if fl.get("ZS.VDI.KFSt") not in (None, 2):
        notes.append(f"ZS.VDI.KFSt={fl.get('ZS.VDI.KFSt')}")
    return "; ".join(notes)


def build_payload(cases: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": "KISSsoft 2026 Z012 (Cylindrical gear pair, ISO 6336 method B)",
        "harvest": meta,
        "note": (
            "Golden samples harvested from the KISSsoft 2026 example archives through COM (GetVar, full precision). "
            "'file' is the official example archive relative to the KISSsoft example directory (C:/KISSsoft 2026/example); "
            "'changes' lists the key=value edits applied to it (UTF-16 single-BOM copy written by the harvester, path in "
            "'variant', absent for unedited cases which are loaded in place; 'insert_after' lists the anchors used for "
            "keys absent in the archive). 'inputs' is the loaded input state, 'flags' the method switches, 'expect' the "
            "recalculated outputs grouped as geometry / k / z / y / results / tolerances. Every whitelisted key is "
            "present in every case; a key GetVar does not deliver is stored as None (never omitted). ZPP[i] is gear i+1 "
            "(ZPP[0] = gear 1 = ZR[0]); ZE / ZH / Zbet / Zeps / sigH0 / sigH are mesh level (ZP[0].Flanke.*), ZNT / ZX "
            "are gear level (ZR[i].Flanke.*), Ybet / Yeps mesh level (ZP[0].Fuss.*). Angles in radians, lengths in mm, "
            "stresses in N/mm2, forces in N, torque in Nm, speed in 1/min, power in kW. Tier A = ISO 6336 method B gate "
            "cases, B = sub-chain / reference, V = variants of '01 Spur (ISO 6336)' (compare against the base case). "
            "YF tolerance state: RechSt.CalcYFWithToleff is not stored in the .Z12 archive and the COM kernel always "
            "calculates with state 3 (= min tolerance, profile shift xE.i = ZR[i].x_YF); all root quantities (YF, YS, "
            "roF, sFn, hF, sigF, SF) are therefore min-state values."
        ),
        "cases": cases,
    }


def write_keymap(cases: dict[str, Any], path: Path) -> None:
    base = cases.get(BASE01) or next(iter(cases.values()))
    lines = [
        "# Z012 key map", "",
        f"Generated {dt.date.today().isoformat()} by `gen_gear_pair_kisssoft.py --keymap`; 'value' = case `{BASE01}` (Tier A base).", "",
        "## Index conventions", "",
        "- `ZR[i]` / `ZPP[i]`: gear index, i=0 is gear 1 (`ZR[0].z`), i=1 is gear 2.",
        "- `ZPP[0]` = gear 1, `ZPP[1]` = gear 2 (verified: report 'Gear 1' YF=1.246 = `ZPP[0].Fuss.YF`, 'Gear 2' YF=1.457 = `ZPP[1].Fuss.YF`; only `ZPP[0]` changes in the `::hob` variant which edits gear 1 only).",
        "- `ZP[0]`: mesh-level quantities of the (single) pair; `ZPP[i]` are the per-gear flank/root results.",
        "- Suffixes `.nul` nominal, `.E` upper (max) tolerance, `.i` lower (min) tolerance, `.m` mean.",
        "- `KM` block (GetVar only, not in the RTF report): `ZR[i].KM.k` span teeth count (input 0 = automatic), `KM.Wk.*` base tangent length, `KM.MdK.*` measurement over balls, `KM.MrK.*` measurement over pins, `KM.sn.*` normal tooth thickness.",
        "- Torque / speed / power inputs: `ZS.Pnominal` (kW; the key appears twice in the archive), `ZR[0].Tnominal`, `ZR[0].nnominal`, `ZR[1].Tnominal`, `ZR[1].nnominal`.",
        "- Material: `ZR[i].mat.bez` (name), `ZR[i].mat.limf` = sigma_Flim, `ZR[i].mat.limh` = sigma_Hlim, `ZR[i].mat.E`, `ZR[i].mat.Rm`, `ZR[i].mat.Rp`, `ZR[i].mat.ny`; roughness at gear level `ZR[i].RZF` / `RZH` / `RAF` / `RAH`.",
        "- Stiffness: `ZP[0].KV.cStr` = c' (single stiffness, RTF 5.2 'Contact stiffness [c_prime]' 12.549 on 01), `ZP[0].KV.cThe` = c'th (17.916), `ZP[0].KV.cg` = c_gamma_alpha (18.841), `ZP[0].KV.cgbet` = c_gamma_beta (16.015).",
        "- `RechSt.CalcYFWithToleff`: YF tolerance state 0 nominal / 1 mean / 2 max / 3 min. Absent from every official .Z12 archive; GetVar reports 3 (min) on every official case (RTF section 6: 'Calculated with generating profile shift coefficient [xE.i]'); `ZR[i].x_YF` echoes the profile shift actually used (= x.i). The COM kernel is pinned to state 3: an inserted file key is ignored, `SetVar` is accepted but `CalculateRetVal()` resets it to 3, and `SaveFile` does not persist it - so the `::yf_*` variants were dropped and only YFState.Min has a KISSsoft reference.",
        "- Normal pressure angle key is `ZS.Geo.alfn` (no `ZS.Geo.alpha`); oil temperature is `ZS.Oil.theOil`; `ZP[0].b` is not returned (use `ZP[0].bMin` / `ZPP[i].Fuss.b`).",
        "- Tool edits through the archive only take effect for 'own input' tool blocks (`DBID=19999`; Hob and PinionCutter blocks of 01 already carry it). The reference profile (rack) of the official cases carries the ISO 53 profile A id 10010 and the kernel reloads the database values, ignoring file edits of `ZR[i].Tool.RefProfile.*` - the `::gear2C` variant therefore also sets `DBID=19999` (the kernel then relabels the profile as 10400 'special profile'); `rhoaP` is echoed as 0 for every rack profile.",
        "- Inputs with a GetVar value come from the loaded module state; if GetVar returns nothing for a whitelisted input / flag key the archive value is used instead. All other groups are pure GetVar values; a key GetVar does not deliver is stored as None (never omitted).",
        "", "## Requested name -> real key", "",
        "Names asked for by the GearPair reconciliation that are not Z012 variables are stored as None placeholders; the real key is:", "",
        "| requested | real key |", "|---|---|",
        *[f"| `{k}` | `{v}` |" for k, v in REAL_KEY_OF.items()],
        "", "## Keys", "",
    ]
    for grp in GROUPS:
        src = base.get(grp) if grp == "inputs" else base.get("expect", {}).get(grp, {})
        lines += [f"### {grp} ({sum(1 for v in src.values() if v is not None)} of {len(src)} keys with a value on 01)", "",
                  "| key | semantics | value (01) |", "|---|---|---|"]
        for k in WHITELIST[grp]:
            lines.append(f"| `{k}` | {_sem(k)}{' (placeholder, not a Z012 key)' if k in PLACEHOLDER_KEYS else ''} | {src.get(k)!r} |")
        absent = [k for k in WHITELIST[grp] if src.get(k) is None and k not in PLACEHOLDER_KEYS]
        lines += ["", f"None on 01 ({len(absent)}): " + (", ".join(f"`{k}`" for k in absent) or "-"), ""]
    fl = base.get("flags", {})
    lines += [f"### flags ({len(fl)} keys)", "", "| key | semantics | value (01) |", "|---|---|---|"]
    lines += [f"| `{k}` | {_sem(k)}{' (placeholder, not a Z012 key)' if k in PLACEHOLDER_KEYS else ''} | {fl.get(k)!r} |" for k in FLAG_KEYS]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_report(records: dict[str, Any], failed: list[str], path: Path) -> None:
    tier_a_failed = [cid for cid in failed if records[cid]["tier"] == "A"]
    lines = [f"# Z012 harvest report ({dt.date.today().isoformat()})", ""]
    if tier_a_failed:
        lines += ["!!! TIER A FAILURES: " + ", ".join(tier_a_failed) + " !!!", ""]
    lines += ["| case | tier | calc | SH1 | SH2 | SF1 | SF2 | YF1 | YF2 | note |", "|---|---|---|---|---|---|---|---|---|---|"]
    for cid, rec in records.items():
        e = rec.get("expect", {})
        r, y = e.get("results", {}), e.get("y", {})
        cells = [r.get("ZPP[0].Flanke.SH"), r.get("ZPP[1].Flanke.SH"), r.get("ZPP[0].Fuss.SF"), r.get("ZPP[1].Fuss.SF"),
                 y.get("ZPP[0].Fuss.YF"), y.get("ZPP[1].Fuss.YF")]
        note = rec.get("tier_note", "")
        if cid in failed:
            note = ("**FAILED** " + rec.get("error", "")[:120] + ("; " if note else "") + note)
        lines.append("| " + " | ".join([cid, rec["tier"], str(rec["calc"]), *[f"{c:.5g}" if isinstance(c, float) else str(c) for c in cells], note]) + " |")
    lines += ["", f"failed ({len(failed)}): {failed}", ""]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="KISSsoft 2026 Z012 golden harvester (pyffalo GearPair)")
    ap.add_argument("--repo", help="pyffalo repo root (default worktree C:/pyffalo-wt/gear-pair-z12-kisssoft; env PYFFALO_ROOT overrides)")
    ap.add_argument("--vars", default=str(DEFAULT_VARS_JSON), help="report variable list json (rpt_vars_final_groups.json)")
    ap.add_argument("--workdir", help="harvest scratch dir (default <repo>/tmp/ai-gear-pair-z12/harvest)")
    ap.add_argument("--trial", metavar="N", help="run only the first N cases, write %%TEMP%%/kisssoft_z12_trial_<N>.json")
    ap.add_argument("--only", help="comma-separated case ids")
    ap.add_argument("--timeout", type=float, default=120.0, help="per-case worker timeout in seconds")
    ap.add_argument("--discover", action="store_true", help="GetVar every variable on case 01 -> <workdir>/discovery_01.json")
    ap.add_argument("--keymap", action="store_true", help="regenerate <workdir>/key_map.md from the existing golden file")
    ap.add_argument("--allow-main", action="store_true", help="permit writing the golden into the main tree C:/pyffalo")
    ap.add_argument("--worker", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.worker:
        return worker(args.worker)

    repo = repo_root(args.repo)
    if not args.allow_main and repo == MAIN_TREE.resolve():
        print(f"REFUSED: repo resolves to the main tree {repo}; pass --repo <worktree> (or --allow-main)", file=sys.stderr)
        return 2
    golden = repo / GOLDEN_REL
    workdir = Path(args.workdir) if args.workdir else repo / "tmp/ai-gear-pair-z12/harvest"
    workdir.mkdir(parents=True, exist_ok=True)

    if args.keymap:
        write_keymap(json.loads(golden.read_text(encoding="utf-8"))["cases"], workdir / "key_map.md")
        print(f"key map written: {workdir / 'key_map.md'}")
        return 0

    cases = list(CASES)
    if args.only:
        wanted = {s.strip() for s in args.only.split(",") if s.strip()}
        cases = [c for c in cases if c["id"] in wanted]
        missing = wanted - {c["id"] for c in cases}
        if missing:
            print(f"unknown case id(s): {sorted(missing)}", file=sys.stderr)
            return 2
    if args.trial:
        cases = cases[:int(args.trial)]
    vdir = workdir / "variants"
    vdir.mkdir(parents=True, exist_ok=True)
    all_names = sorted(set(load_var_names(Path(args.vars))) | set(EXTRA_DISCOVERY_KEYS))  # report vars + whitelist
    print(f"repo={repo}\nworkdir={workdir}\ngetvar names={len(all_names)}\ncases={len(cases)}", flush=True)

    if args.discover:
        names = sorted(set(all_names) | set(EXTRA_DISCOVERY_KEYS))
        res = run_case(CASES[0], workdir, names, args.timeout, vdir)
        if not res.get("ok"):
            print(f"discovery failed: {res.get('error')}")
            return 1
        got = {k: v for k, v in res["vars"].items() if v is not None}
        out = {"id": CASES[0]["id"], "calc": res["calc"], "message": res.get("message"), "timings": res["timings"],
               "n_requested": len(names), "n_nonnull": len(got), "vars": got,
               "missing": sorted(set(names) - set(got))}
        (workdir / "discovery_01.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"discovery: calc={res['calc']} timings={res['timings']} nonnull={len(got)}/{len(names)}")
        return 0

    records: dict[str, Any] = {}
    failed: list[str] = []
    version: dict[str, Any] | None = None
    t_all = time.time()
    for n, case in enumerate(cases, 1):
        print(f"[{n}/{len(cases)}] {case['id']} (tier {case['tier']}) ...", flush=True)
        res = run_case(case, workdir, all_names, args.timeout, vdir)
        version = version or res.get("kisssoft_version")
        fdict = z12_dict(read_z12(Path(res.get("variant", "")))) if res.get("variant") and Path(res["variant"]).exists() else {}
        rec = pick(res, case, fdict, repo)
        records[case["id"]] = rec
        line = f"    {'OK  ' if rec['calc'] else 'FAIL'} calc={rec['calc']} wall={res.get('wall')}s timings={res.get('timings')}"
        if res.get("error"):
            line += f" error={res['error'][:300]}"
        print(line, flush=True)
        if not rec["calc"]:
            failed.append(case["id"])
    # Failed official cases (Tier A / B) block the golden; failed variants (Tier V) are skipped and reported.
    blocking = [cid for cid in failed if records[cid]["tier"] in REQUIRED_TIERS]
    skipped = [cid for cid in failed if records[cid]["tier"] not in REQUIRED_TIERS]
    golden_records = {cid: rec for cid, rec in records.items() if cid not in skipped}
    meta = {"date": dt.datetime.now().isoformat(timespec="seconds"), "progid": PROGID, "module": MODULE,
            "kisssoft_release": "2026", "kisssoft": version, "example_dir": str(KS_EX), "repo": str(repo),
            "n_cases": len(golden_records), "n_failed": len(failed), "failed": failed, "skipped": skipped,
            "seconds": round(time.time() - t_all, 1), "vars_source": str(args.vars), "n_vars": len(all_names)}
    text = json.dumps(build_payload(golden_records, meta), ensure_ascii=False, indent=1)
    write_report(records, failed, workdir / "harvest_report.md")
    write_keymap(records, workdir / "key_map.md")
    if args.trial or args.only:
        out = Path(os.environ.get("TEMP", str(workdir))) / f"kisssoft_z12_trial_{safe_name(args.only or args.trial)[:40]}.json"
        out.write_text(text, encoding="utf-8")
        print(f"trial written: {out} ({len(text) / 1024:.0f} KB, {len(records)} cases)")
        return 0
    if blocking:
        (workdir / "kisssoft_z12_partial.json").write_text(text, encoding="utf-8")
        print("TIER A/B FAILURE(S): " + ", ".join(blocking), file=sys.stderr)
        print("金样保持原样 (golden left untouched); partial result in " + str(workdir / "kisssoft_z12_partial.json"), file=sys.stderr)
        return 1
    golden.parent.mkdir(parents=True, exist_ok=True)
    if golden.exists():
        bak = workdir / "kisssoft_z12.previous.json"
        bak.write_bytes(golden.read_bytes())
    golden.write_text(text, encoding="utf-8")
    print(f"golden written: {golden} ({len(text) / 1024:.0f} KB, {len(golden_records)} cases, skipped variants={skipped})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
