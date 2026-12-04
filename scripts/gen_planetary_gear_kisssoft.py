"""KISSsoft 2026 Z014 golden harvester for pyffalo ``PlanetaryGear`` (planetary stage, ISO 6336).

One case = one COM session (Dispatch -> SetSilentMode(True) -> GetModule("Z014", True) ->
LoadFile(variant) -> anchor check (ZR[0].z) -> CalculateRetVal() -> GetVar(all report vars) ->
ReleaseModule). All values are taken from GetVar (full precision); RTF reports are not needed. The
generic archive / COM helpers are imported from ``gen_gear_pair_kisssoft`` (same Z12-style UTF-16
single-BOM archive format).

Usage::

    python gen_planetary_gear_kisssoft.py            # full harvest -> golden json (GOLDEN_REL)
    python gen_planetary_gear_kisssoft.py --trial 2  # first 2 cases -> %TEMP% trial json
    python gen_planetary_gear_kisssoft.py --only "01 Spur Planetary (ISO 6336)"
    python gen_planetary_gear_kisssoft.py --discover  # case 01, every var -> discovery_01.json
    python gen_planetary_gear_kisssoft.py --keymap    # rewrite <workdir>/key_map.md from golden

Each case runs in a worker subprocess (``--worker <job.json>``) so a hanging CalculateRetVal can be
abandoned after ``--timeout`` seconds (default 120 s). Only ``KISSsoftCOM*.exe`` leftovers are ever
terminated - never the user's ``KISSsoft.exe`` GUI.

Counter-intuitive findings (2026-12-02, all verified by GetVar on the official cases):

* Index map: ``ZR[0]`` sun, ``ZR[1]`` planet, ``ZR[2]`` ring (ring z NEGATIVE, ``x.nul`` = -xr);
  ``ZP[0]`` sun-planet mesh, ``ZP[1]`` planet-ring mesh (``a`` negative); ``ZPP[0..3]`` = sun|mesh0,
  planet|mesh0, planet|mesh1, ring|mesh1. Planet count is ``INP04Ein.AnzZwiR``; the assembly check
  (Zs+Zr) mod Np is ``INP04Ein.FlagCheckMont``.
* The Z014 RPT templates (``C:/KISSsoft 2026/rpt/Z014*.RPT``) expose only 122 brace variables - far
  too few - so the GetVar name list is the Z12 report-variable catalogue
  (``references/z12_report_vars.json``) remapped (``ZR[0]`` -> ``ZR[0..2]``, ``ZPP[0]`` ->
  ``ZPP[0..3]``, ``ZP[0]`` -> ``ZP[0..1]``) plus every archive key of the official cases and the
  planetary extras below.
* Ring root factors: KISSsoft calculates YF/YS of the internal gear with the pinion cutter (report
  line "Internal toothing: calculation of YF and YS with pinion type cutter, z0=30, x0=0.100,
  rhoaP0*=0.200") and a 60 deg tangent (``alpha_sFn = 60.00``), not the 30 deg of external gears.
* ``ZR[1].Fuss.Kwb = 0.7`` is the planet alternating-bending factor YM (planet teeth are loaded from
  both flanks); sun and ring carry 1.0.
* ``ZPP[2].Flanke.ZBD`` (planet in the internal mesh) is 1.037 on case 01 while the ring side stays
  1.0: the single-pair contact factor of the internal mesh is evaluated on the planet only.
* ``ZW`` of the ring against a case-hardened sun/planet depends on BOTH hardnesses (KISSsoft 2026
  two-parameter law, not reconstructed): it is independent of sigma_Hlim and, for a planet of >=
  ~500 HV, collapses to the linear law ``ZW = 1 + 5.071e-4 * (311.06 - HV_ring)`` (clipped at 1).
* Material edits through the file: changing ``ZR[i].mat.DBID`` is mostly ignored by the kernel (the
  archived values win); to change a material set ``DBID=19999`` (own input) and write typ / haerte /
  haerteDim / haerteCore / behandlung / isoclass / limh / limf explicitly. ``mat.limh`` alone IS
  honoured.
* ``ReportWithParameters(template, out, 0, 0)`` renders the RTF report of the loaded module (type
  0 = RTF only); the ``rpt/`` glob is case-insensitive, so ``Z014*.rpt`` / ``Z014*.RPT`` duplicate.
* Hob variants: a non-topping hob (``Tool.type 0``, ``Hob.topping false``) cuts only the root (its
  tip ``haP0`` / ``rhoaP0``); the tip circle keeps coming from the reference profile (``haP``). Hob
  coefficients equal to the rack values therefore reproduce the rack case bit for bit - the first
  harvest carried such a dead variant. A topping hob cuts the tip too (``da = d + 2 mn (hfP0 + x)``,
  no ``k·mn`` shortening).
* Booleans in the archive are parsed literally: only the exact string ``false`` is false; ``False``
  (Python ``str(False)``) is read as ``true``. Write Python bools through ``setkey``, which formats
  them lower-case.
* ``ZR[1].Fuss.Kwb`` is recomputed by the kernel (``Zst.KwbVariant 0``: planet = 0.7): a file edit
  to 1.0 is ignored, so there is no "planet without alternating bending" variant.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_gear_pair_kisssoft import (  # noqa: E402
    DEFAULT_VARS_JSON,
    ISO6336_METH_ID,
    KS_EX,
    MAIN_TREE,
    PROGID,
    _gv,
    _typed,
    kill_com_leftovers,
    read_z12,
    repo_root,
    safe_name,
    setkey,
    write_z12,
    z12_dict,
)

MODULE = "Z014"
DEFAULT_REPO = Path("C:/pyffalo-wt/planetary-gear-z14-kisssoft")
GOLDEN_REL = "tests/golden/planetary_gear/kisssoft_z14.json"
BASE01 = "01 Spur Planetary (ISO 6336)"
ALFN = "0.34906585039886589561"
# Index ranges of the remapped Z12 catalogue on Z014
_IDX = {"ZR": (0, 1, 2), "ZPP": (0, 1, 2, 3), "ZP": (0, 1)}
_GROUP_OF = {
    "几何": "geometry",
    "载荷": "inputs",
    "K系数": "k",
    "Z系数(接触)": "z",
    "X系数(其它)": "z",
    "寿命系数": "life",
    "Y系数(弯曲)": "y",
    "SH接触安全": "results",
    "SF弯曲安全": "results",
    "齿根": "root",
}


def _c(cid: str, base: str, tier: str) -> dict[str, Any]:
    return {"id": cid, "base": base, "changes": [], "tier": tier}


def _v(
    tag: str, changes: list[list[Any]], tier: str = "V", insert_after: list[list[str]] | None = None
) -> dict[str, Any]:
    case: dict[str, Any] = {
        "id": f"{BASE01}::{tag}",
        "base": f"{BASE01}.Z14",
        "changes": changes,
        "tier": tier,
    }
    if insert_after:
        case["insert_after"] = insert_after
    return case


# Tool blocks of 01 carry DBID=19999 (own input) with zeroed coefficients, so hob / shaper variants
# only need the block values. The hob coefficients deliberately differ from the rack profile of 01
# (haP 1.0 / hfP 1.25 / rhofP 0.38): a non-topping hob cuts the root with its tip (haP0 / rhoaP0)
# while the tip keeps coming from the reference profile (haP), so hob coefficients equal to the
# rack values reproduce the rack case bit for bit (first harvest: identical SH / roF to 1e-15) and
# prove nothing. A topping hob additionally cuts the tip (da = d + 2·mn·(hfP0 + x), no k·mn).
HOB_SUN = [
    ["ZR[0].Tool.Hob.mn", 1.3],
    ["ZR[0].Tool.Hob.alf_n", ALFN],
    ["ZR[0].Tool.Hob.haP0", 1.4],
    ["ZR[0].Tool.Hob.rhoaP0", 0.2],
    ["ZR[0].Tool.Hob.hfP0", 1.25],
    ["ZR[0].Tool.Hob.rhofP0", 0.25],
    ["ZR[0].Tool.Hob.hprP0", 0],
    ["ZR[0].Tool.Hob.alf_prP0", 0],
    ["ZR[0].Tool.Hob.topping", False],
    ["ZR[0].Tool.Hob.sP0", 1.570796326794896558],
]
HOB_SUN_TOP = [[k, True if k.endswith(".topping") else v] for k, v in HOB_SUN]
SHAPER_PLANET = [
    ["ZR[1].Tool.PinionCutter.automatic", False],
    ["ZR[1].Tool.PinionCutter.mn", 1.3],
    ["ZR[1].Tool.PinionCutter.alf_n", ALFN],
    ["ZR[1].Tool.PinionCutter.beta", 0],
    ["ZR[1].Tool.PinionCutter.z0", 30],
    ["ZR[1].Tool.PinionCutter.x0", 0.1],
    ["ZR[1].Tool.PinionCutter.haP0", 1.25],
    ["ZR[1].Tool.PinionCutter.hfP0", 1.25],
    ["ZR[1].Tool.PinionCutter.rhoaP0", 0.38],
    ["ZR[1].Tool.PinionCutter.rhofP0", 0],
    ["ZR[1].Tool.PinionCutter.formOfTip", 2],
    ["ZR[1].Tool.PinionCutter.champfer", 0],
    ["ZR[1].Tool.PinionCutter.angle", 0],
    ["ZR[1].Tool.PinionCutter.topping", False],
]

# Tier A = ISO 6336 method B gate, B = sub-chain / reference-only, V = variant of 01.
# 02 (AGMA 2101) and 03 (helical, beta = 10 deg) are stored as reference only: PlanetaryGear is
# spur-only and ISO 6336 only; their results are compared on no quantity.
CASES: list[dict[str, Any]] = [
    _c(BASE01, f"{BASE01}.Z14", "A"),
    _c("01a Spur Planetary (Misalignment)", "01a Spur Planetary (Misalignment).Z14", "B"),
    _c("02 Spur Planetary (AGMA 2101)", "02 Spur Planetary (AGMA 2101).Z14", "B"),
    _c(
        "03 Helical Planetary (Annex E Shaft For Planet)",
        "03 Helical Planetary (Annex E Shaft For Planet).Z14",
        "B",
    ),
    # ---- Variants of 01 (changes recorded in full) ----
    _v("sun_hob", [["ZR[0].Tool.type", 0], *HOB_SUN]),
    _v("sun_hob_topping", [["ZR[0].Tool.type", 0], *HOB_SUN_TOP]),
    _v("planet_shaper", [["ZR[1].Tool.type", 1], *SHAPER_PLANET]),
    _v("ring_rack", [["ZR[2].Tool.type", 2]]),  # internal gear generated by the reference rack
    _v("iso1995", [["RechSt.TolISO1328v1995", True]]),
]
# Dropped after probing: `ZR[1].Fuss.Kwb = 1.0` (planet without alternating bending) changes
# nothing -- with `Zst.KwbVariant = 0` KISSsoft recomputes YM = 0.7 for the planet itself.
REQUIRED_TIERS = {"A", "B"}

# ----------------------------------------------------------------------------------------------
# Variable whitelist: remapped Z12 catalogue + planetary extras (returned by GetVar on Z014)
# ----------------------------------------------------------------------------------------------
_IDX_RE = re.compile(r"^(ZR|ZPP|ZP)\[(\d+)\]\.(.+)$")


def _remap(name: str) -> list[str]:
    m = _IDX_RE.match(name)
    if m:
        return [f"{m.group(1)}[{i}].{m.group(3)}" for i in _IDX[m.group(1)]]
    if name.startswith("ZkegR"):
        return []
    return [name]


def _catalogue() -> dict[str, list[str]]:
    """group -> sorted names: Z12 report-variable catalogue remapped onto the Z014 index ranges."""
    out: dict[str, set[str]] = {}
    for grp, names in json.loads(DEFAULT_VARS_JSON.read_text(encoding="utf-8")).items():
        dst = out.setdefault(_GROUP_OF.get(grp, "results"), set())
        for n in names:
            dst.update(_remap(n))
    return {g: sorted(v) for g, v in out.items()}


def _archive_keys() -> set[str]:
    keys: set[str] = set()
    for case in CASES:
        if case["tier"] in REQUIRED_TIERS:
            keys |= set(z12_dict(read_z12(KS_EX / case["base"])))
    return keys


_GEARS = (0, 1, 2)
_INPUT_ZR = (
    "z",
    "x.nul",
    "x.E",
    "x.i",
    "b",
    "Tnominal",
    "nnominal",
    "d",
    "di",
    "dB",
    "kXmn",
    "Vqual",
    "Rqual",
    "RZH",
    "RZF",
    "RAH",
    "RAF",
    "Fased",
    "AngleFaseb",
    "Faseb",
    "KopfKant",
    "Ada_Flag",
    "NLFlag",
    "kFlag",
    "dMFlag",
    "kFaktorFlag",
    "MG.flagDeviation",
    "RZFlag",
    "As.nul",
    "As.E",
    "As.i",
    "Ada.nul",
    "Ada.E",
    "Ada.i",
    "Adf.nul",
    "Adf.E",
    "Adf.i",
    "Adf_input",
    "AdaTolName",
    "AdfTolName",
    "ZDTolName",
    "TolerancesOwnInput",
    "Fuss.Kwb",
    "Fuss.Kwb_nominal",
    "Fuss.Kwb2",
    "KM.k",
    "KM.DMeff",
    "KM_SP.DMeff",
    "dRing",
    "diCalc",
    "sr",
    "Mass",
    "TraeghMom",
    "NL",
    "H",
    "n",
    "x_YF",
)
_MAT = (
    "bez",
    "DBID",
    "typ",
    "limh",
    "limf",
    "E",
    "ny",
    "haerte",
    "haerteDim",
    "haerteCore",
    "haerteCoreDim",
    "behandlung",
    "isoclass",
    "Rm",
    "Rp",
    "rzf",
    "rzh",
)
_TOOL = (
    "type",
    "q",
    "qTol",
    "finishing",
    "pr",
    *[
        f"RefProfile.{k}"
        for k in ("DBID", "name", "haP", "hfP", "rhofP", "rhoaP", "hprP", "alf_prP", "input")
    ],
    *[f"Involute.{k}" for k in ("haP", "hfP", "rhofP", "rhoaP")],
    *[
        f"Hob.{k}"
        for k in (
            "DBID",
            "mn",
            "alf_n",
            "haP0",
            "rhoaP0",
            "hfP0",
            "rhofP0",
            "hprP0",
            "alf_prP0",
            "sP0",
            "topping",
            "name",
            "input",
        )
    ],
    *[
        f"PinionCutter.{k}"
        for k in (
            "DBID",
            "mn",
            "alf_n",
            "beta",
            "automatic",
            "z0",
            "x0",
            "formOfTip",
            "haP0",
            "hfP0",
            "rhoaP0",
            "rhofP0",
            "hprP0",
            "alf_prP0",
            "champfer",
            "angle",
            "topping",
            "haP",
            "input",
            "dFa0",
            "dFf0",
            "name",
            "a0.nul",
            "a0.E",
            "a0.i",
        )
    ],
)
_INPUT_ZS = (
    *[f"Geo.{k}" for k in ("mn", "mt", "alfn", "beta", "x", "b")],
    "KA",
    "H",
    "Pnominal",
    "Kgam",
    "Kgam_applicationLevel",
    "KVcalc",
    "KVmax",
    "KHbmax",
    "Qv",
    "Yst_input",
    "lifeFactor",
    "ISOReliabilityH",
    "ISOReliabilityF",
    "ED",
    "GetriebeBA",
    "LKflag",
    "LK.Name",
    "MontageAr",
    "AnzRad",
    "AnzPaar",
    "v",
    "NurGeometrie",
    "PfeilZahn",
    "Schmier",
    "SSi_fix.Flanke",
    "SSi_fix.Fuss",
    "Oil.theOil",
    "Oil.SchmierTypID",
    "Oil.SchmierungsArt",
    *[
        f"Planet.{k}"
        for k in (
            "MontFlag",
            "Lag",
            "ActivatePairCalculation",
            "a1ANDa2",
            "ftorr",
            "lpla",
            "TStegnominal",
            "nStegnominal",
            "torqueDirectionCarrier",
            "TipClearance",
            "EqualSpacing",
            "clockwise",
            "nSteg",
            "TSteg",
            "TStegdocument",
            "phaseType",
        )
    ],
    "settingsEL.PlanetSystem.calcMethod",
    "settingsEL.PlanetSystem.KHbetaSelectionMethod",
    "settingsEL.a",
    "settingsEL.aInput",
    "Oil.nu40",
    "Oil.theOil",
    "Oil.theTemp",
    *[f"VDI.{k}" for k in ("KFSt", "SFSt_Rim", "SFSt_noRim", "SF_Rim", "SF_noRim")],
)
_INPUT_ZP = (
    "a",
    "ad",
    "uDIN",
    "alfwt",
    "Aa.E",
    "Aa.i",
    "Aa.nul",
    "AXTolID",
    "AXTolName",
    "L.E",
    "L.i",
    "ThetaM",
    "dampingRatio",
    "my",
    "KHbPlanet",
    "KHb_PC",
    "KHb_nominal",
    "KV.KV",
    "KHb",
    "KHa",
    "KFb",
    "KFa",
    "MasterGearConsiderVcq",
    "ScoringStandard",
)
_INPUT_OTHER = (
    "INP04Ein.AnzZwiR",
    "INP04Ein.AchsKranz",
    "INP04Ein.FlagCheckMont",
    "INP04Ein.DoppelPlanetenStufe",
    "INP04Ein.FlagNurGeom",
    "INP04Ein.FlagHochVerz",
    "INP04Ein.FlagSpezGleit",
    "INP04Ein.FlagSpitzZahn",
    "INP04Ein.FlagGanzZ",
    "INP04Ein.MaxAnzL",
    "INP03Ein.PlanetOptNoP",
    *[f"INP04EinR[{i}].{k}" for i in _GEARS for k in ("FlagFIXx", "FlagFIXz")],
    "ZF.dTol",
    "ZF.snTol",
    "ZF.actual",
    "ZF.approximationType",
    *[f"ZF.definition[{i}]" for i in (0, 1, 2, 3)],
)
FLAG_KEYS = [
    "RechSt.RechenMethID",
    "RechSt.RechenMeth",
    "RechSt.RechenMethName",
    "RechSt.RechenMethSpez",
    "RechSt.MethodeBCD",
    "RechSt.CalcYFWithToleff",
    "RechSt.CalcWithMidTol",
    "RechSt.ZahnFoObsieger",
    "RechSt.TolISO1328v1995",
    "RechSt.isTolDIN3965v2023",
    "RechSt.TolDIN3962",
    "RechSt.TolMethode",
    "RechSt.TolWahl",
    "RechSt.GeometrieMeth",
    "RechSt.Konfig",
    "RechSt.PlanetStufe",
    "RechSt.ZahnTyp",
    "RechSt.asymmetric",
    "RechSt.VDI2737Calc",
    "RechSt.YSObsieger",
    "RechSt.Yfflag",
    "RechSt.roF_ISO2006version",
    "RechSt.DoNotLimitValuesForTolerance",
    "RechSt.KstMeth",
    "RechSt.OverloadCase",
    "RechSt.CRflag",
    "RechSt.KRflag",
    "RechSt.KTflag",
    "RechSt.ZLflag",
    "RechSt.ZVflag",
    "RechSt.ZRflag",
    "RechSt.ZWflag",
    "RechSt.ZXflag",
    "RechSt.XLflag",
    "RechSt.Ydrelflag",
    "RechSt.YRflag",
    "RechSt.YXflag",
    "RechSt.YBflag",
    "RechSt.YCHDflag",
    "RechSt.ZCHDflag",
    "RechSt.UnderCut",
    "RechSt.ToothStifness",
    "RechSt.reliabilityCalculationMethod",
    "RechSt.CalcMeth",
    "ZS.AGMArech",
    "ZS.VDI.KFSt",
    "ZS.VDI.BeanspFall",
    "ZS.isPlastic",
    "ZS.ISOReliabilityF",
    "ZS.ISOReliabilityH",
    "ZS.lifeFactor",
    "ZS.AnzRad",
    "ZS.AnzPaar",
    "ZS.Oil.SchmierTypID",
    "ZS.Oil.SchmierungsArt",
    "ZS.KVcalc",
    "ZS.KHbmax",
    "ZS.KVmax",
    "Zst.KHaFlag",
    "Zst.KHbVariant",
    "Zst.KVFlag",
    "Zst.KgamVariant",
    "Zst.QvFlag",
    "Zst.KwbVariant",
    "Zst.da_fix",
    "Zst.df_fix",
    "Zst.fmaFlag",
    "Zst.fshFlag",
    "Zst.cg_for_KHb",
    "Zst.GeoFehler",
    "Zst.SumXspez",
    "Zst.SpezVar2",
    "Zst.YM_compression",
    "INP04Ein.FlagCheckMont",
    "INP04Ein.FlagNurGeom",
    "INP04Ein.DoppelPlanetenStufe",
    "ZS.settingsEL.PlanetSystem.calcMethod",
    "ZS.settingsEL.PlanetSystem.KHbetaSelectionMethod",
    *[f"INP04EinR[{i}].FlagFIXx" for i in _GEARS],
    *[f"INP04EinR[{i}].FlagFIXz" for i in _GEARS],
]


def _build_whitelist() -> dict[str, list[str]]:
    wl = _catalogue()
    extra_inputs = (
        *[f"ZR[{i}].{k}" for i in _GEARS for k in _INPUT_ZR],
        *[f"ZR[{i}].mat.{k}" for i in _GEARS for k in _MAT],
        *[f"ZR[{i}].Tool.{k}" for i in _GEARS for k in _TOOL],
        *[f"ZS.{k}" for k in _INPUT_ZS],
        *[f"ZP[{i}].{k}" for i in (0, 1) for k in _INPUT_ZP],
        *_INPUT_OTHER,
    )
    wl["inputs"] = sorted(set(wl["inputs"]) | set(extra_inputs))
    # KM block (GetVar only, not in the Z12 report catalogue and not in the archive):
    # normal tooth thickness, base tangent length and measurement over balls per state
    wl["geometry"] = sorted(
        set(wl["geometry"])
        | {
            f"ZR[{i}].KM.{k}"
            for i in _GEARS
            for k in (
                "sn.nul",
                "sn.E",
                "sn.i",
                "Wk.nul",
                "Wk.E",
                "Wk.i",
                "MdK.nul",
                "MdK.E",
                "MdK.i",
            )
        }
    )
    # tolerance tables / names out of the result catalogue into their own group
    tol = {k for k in wl["results"] if ".Tol." in k or "TolName" in k or "OwnInput" in k}
    wl["results"] = sorted(set(wl["results"]) - tol)
    wl["tolerances"] = sorted(tol)
    return wl


WHITELIST: dict[str, list[str]] = _build_whitelist()
GROUPS = ("inputs", "geometry", "k", "z", "life", "y", "root", "results", "tolerances")
PLACEHOLDER_KEYS: frozenset[str] = frozenset()
REAL_KEY_OF: dict[str, str] = {
    "INP04Ein.AnzZwiR": "planet count Np (Z14 archive key; GetVar delivers it)",
    "Np": "INP04Ein.AnzZwiR",
    "ZP[i].v": "ZS.v (pitch line velocity of the stage)",
    "ZPP[i].Fuss.YM": "ZR[i].Fuss.Kwb (alternating bending factor; planet 0.7)",
    "ZP[1].a": "negative for the internal mesh (-a)",
}
SEMANTICS: dict[
    str, str
] = {}  # key -> one-line semantics for key_map.md (see gen_gear_pair_kisssoft for the Z12 base)
EXTRA_DISCOVERY_KEYS = sorted({k for g in WHITELIST.values() for k in g} | set(FLAG_KEYS))


def _sem(k: str) -> str:  # noqa: ANN001
    return SEMANTICS.get(k, "")


# ----------------------------------------------------------------------------------------------
# Z14 archive IO (same format as Z12)
# ----------------------------------------------------------------------------------------------
def write_variant(base: Path, case: dict[str, Any], outdir: Path) -> tuple[Path, dict[str, str]]:
    """Apply the case edits; an unedited case is loaded from the official archive itself."""
    text = read_z12(base)
    if not case["changes"]:
        return base, z12_dict(text)
    anchors = dict(case.get("insert_after", []))
    for key, val in case["changes"]:
        text = setkey(text, key, val, anchors.get(key))
    outdir.mkdir(parents=True, exist_ok=True)
    vpath = outdir / (safe_name(case["id"]) + ".Z14")
    write_z12(vpath, text)
    return vpath, z12_dict(text)


# ----------------------------------------------------------------------------------------------
# COM session (worker side)
# ----------------------------------------------------------------------------------------------
def worker(job_path: str) -> int:
    """Run one case in this (child) process and write job['out'] json."""
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    vpath = Path(job["variant"])
    res: dict[str, Any] = {
        "id": job["id"],
        "variant": str(vpath),
        "ok": False,
        "calc": False,
        "vars": {},
        "expected_z": job["expected_z"],
        "timings": {},
    }
    ks = None

    def done() -> int:
        try:
            if ks is not None:
                ks.ReleaseModule()
        except Exception:  # noqa: BLE001
            pass
        res["timings"]["total"] = round(
            sum(v for v in res["timings"].values() if isinstance(v, float)), 2
        )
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
            res["kisssoft_version"] = {
                "version": str(ks.GetKsoftVersion()),
                "patch": str(ks.GetKsoftPatchLevel()),
                "language": ks.GetLanguage(),
            }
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
            res["error"] = (
                f"anchor check failed: ZR[0].z GetVar={z0!r}, archive={exp!r} (empty module?)"
            )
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


def run_case(
    case: dict[str, Any], workdir: Path, names: list[str], timeout: float, vdir: Path
) -> dict[str, Any]:
    vpath, fdict = write_variant(KS_EX / case["base"], case, vdir)
    jobs = workdir / "jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    stem = safe_name(case["id"])
    job = {
        "id": case["id"],
        "variant": str(vpath.resolve()),
        "expected_z": fdict.get("ZR[0].z"),
        "vars": names,
        "out": str((jobs / f"{stem}.json").resolve()),
    }
    jpath = jobs / f"{stem}.job.json"
    jpath.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    t0 = time.time()
    try:
        cp = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--worker", str(jpath)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        if cp.returncode != 0 and not Path(job["out"]).exists():
            return {
                "id": case["id"],
                "ok": False,
                "calc": False,
                "error": f"worker exit {cp.returncode}: {cp.stderr[-600:]}",
                "vars": {},
                "timings": {},
            }
    except subprocess.TimeoutExpired:
        kill_com_leftovers(f"timeout {timeout:.0f}s in case {case['id']!r}")
        return {
            "id": case["id"],
            "ok": False,
            "calc": False,
            "error": f"timeout after {timeout:.0f}s",
            "vars": {},
            "timings": {},
        }
    res = json.loads(Path(job["out"]).read_text(encoding="utf-8"))
    res["wall"] = round(time.time() - t0, 1)
    return res


# ----------------------------------------------------------------------------------------------
# Harvest orchestration
# ----------------------------------------------------------------------------------------------
def pick(
    res: dict[str, Any], case: dict[str, Any], fdict: dict[str, str], repo: Path | None = None
) -> dict[str, Any]:
    """Golden record of one case: GetVar values (+ archive fallback for inputs / flags).

    Every whitelisted key is present; a key GetVar does not deliver is stored as None.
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
        rec["variant"] = vpath.as_posix()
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
    # the fed value wins in 'inputs' (the kernel may echo a derived value instead)
    for k, val in case["changes"]:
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
        rec["tier_note"] = (
            "CalculateRetVal returned False / case failed; results are stale or missing"
        )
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
        name = fl.get("RechSt.RechenMethName")
        notes.append(f"calculation method id {meth} ({name}) is not ISO 6336 method B")
    if str(fl.get("ZS.AGMArech", 0)) not in ("0", "False"):
        notes.append("AGMA calculation active (ZS.AGMArech != 0)")
    beta = rec.get("inputs", {}).get("ZS.Geo.beta")
    if beta and abs(float(beta)) > 1e-12:
        deg = float(beta) * 180 / 3.141592653589793
        notes.append(f"helical stage (beta = {deg:.3g} deg) - PlanetaryGear is spur-only")
    if fl.get("RechSt.TolISO1328v1995") is True:
        notes.append("tolerances per ISO 1328 (1995)")
    if fl.get("RechSt.asymmetric") is True:
        notes.append("asymmetric gear teeth")
    if fl.get("ZS.VDI.KFSt") not in (None, 2, -1):
        notes.append(f"ZS.VDI.KFSt={fl.get('ZS.VDI.KFSt')}")
    return "; ".join(notes)


def build_payload(cases: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": "KISSsoft 2026 Z014 (Planetary stage, ISO 6336 method B)",
        "harvest": meta,
        "note": (
            "Golden samples harvested from the KISSsoft 2026 example archives through "
            "COM (GetVar, full precision). 'file' is the official example archive relative "
            "to the KISSsoft example directory (C:/KISSsoft 2026/example); 'changes' lists "
            "the key=value edits applied to it (UTF-16 single-BOM copy written by the "
            "harvester, path in 'variant', absent for unedited cases which are loaded in "
            "place). 'inputs' is the loaded input state, 'flags' the method switches, "
            "'expect' the recalculated outputs grouped as geometry / k / z / life / y / "
            "root / results / tolerances. Every whitelisted key is present in every case; "
            "a key GetVar does not deliver is stored as None (never omitted). Index map: "
            "ZR[0] sun, ZR[1] planet, ZR[2] ring (z negative, x.nul = -xr); ZP[0] sun-planet "
            "mesh, ZP[1] planet-ring mesh (a negative); ZPP[0] sun|mesh0, ZPP[1] "
            "planet|mesh0, ZPP[2] planet|mesh1, ZPP[3] ring|mesh1. Angles in radians, "
            "lengths in mm, stresses in N/mm2, forces in N, torque in Nm, speed in 1/min, "
            "power in kW. Tier A = ISO 6336 method B gate cases, B = sub-chain / "
            "reference-only (01a misalignment, 02 AGMA, 03 helical), V = variants of '01 "
            "Spur Planetary (ISO 6336)'. YF tolerance state: the COM kernel always "
            "calculates with state 3 (= min tolerance, profile shift xE.i = ZR[i].x_YF); "
            "all root quantities (YF, YS, roF, sFn, hF, sigF, SF) are therefore min-state "
            "values. ZR[i].Fuss.Kwb is the alternating bending factor YM (planet 0.7)."
        ),
        "cases": cases,
    }


def write_keymap(cases: dict[str, Any], path: Path) -> None:
    base = cases.get(BASE01) or next(iter(cases.values()))
    lines = [
        "# Z014 key map",
        "",
        f"Generated {dt.date.today().isoformat()} by `gen_planetary_gear_kisssoft.py "
        f"--keymap`; 'value' = case `{BASE01}` (Tier A base).",
        "",
        "## Index conventions",
        "",
        "- `ZR[0]` sun, `ZR[1]` planet, `ZR[2]` ring (z NEGATIVE, `x.nul` = -xr); `ZP[0]` "
        "sun-planet mesh, `ZP[1]` planet-ring mesh (`a` negative).",
        "- `ZPP[0]` sun|mesh0, `ZPP[1]` planet|mesh0, `ZPP[2]` planet|mesh1, `ZPP[3]` "
        "ring|mesh1 (verified: hF 1.8607 / 1.8691 / 1.6891 / 1.9187 vs report 'Gear 1..4').",
        "- Planet count `INP04Ein.AnzZwiR`; assembly check `INP04Ein.FlagCheckMont`; "
        "`ZS.Planet.*` carrier / planet-bearing inputs (`TStegnominal` in Nm, `lpla` pin "
        "length).",
        "- Suffixes `.nul` nominal, `.E` upper (max) tolerance, `.i` lower (min) tolerance.",
        "- Ring root factors: pinion cutter (`ZR[2].Tool.PinionCutter.*`, z0=30 x0=0.1 on "
        "01) and a 60 deg tangent; `ZR[i].Fuss.Kwb` = alternating bending factor YM "
        "(planet 0.7).",
        "- `ZPP[2].Flanke.ZBD` is the planet single-pair contact factor of the internal "
        "mesh (1.037 on 01); `ZPP[3].Flanke.ZBD` = 1.",
        "- Material: `ZR[i].mat.bez`, `mat.limf`, `mat.limh`, `mat.E`, `mat.ny`, `mat.typ`, "
        "`mat.haerte`/`haerteDim`; roughness `ZR[i].RZF` / `RZH`.",
        "- Stiffness: `ZP[i].KV.cStr` = c', `KV.cThe` = c'th, `KV.cg` = c_gamma_alpha, "
        "`KV.cgbet` = c_gamma_beta; `ZP[i].KHbPlanet` = per-planet KHbeta (comma list).",
        "",
        "## Requested name -> real key",
        "",
        "| requested | real key |",
        "|---|---|",
        *[f"| `{k}` | `{v}` |" for k, v in REAL_KEY_OF.items()],
        "",
        "## Keys",
        "",
    ]
    for grp in GROUPS:
        src = base.get(grp) if grp == "inputs" else base.get("expect", {}).get(grp, {})
        n_val = sum(1 for v in src.values() if v is not None)
        lines += [
            f"### {grp} ({n_val} of {len(src)} keys with a value on 01)",
            "",
            "| key | semantics | value (01) |",
            "|---|---|---|",
        ]
        for k in WHITELIST[grp]:
            lines.append(f"| `{k}` | {_sem(k)} | {src.get(k)!r} |")
        absent = [k for k in WHITELIST[grp] if src.get(k) is None]
        lines += [
            "",
            f"None on 01 ({len(absent)}): " + (", ".join(f"`{k}`" for k in absent) or "-"),
            "",
        ]
    fl = base.get("flags", {})
    lines += [
        f"### flags ({len(fl)} keys)",
        "",
        "| key | semantics | value (01) |",
        "|---|---|---|",
    ]
    lines += [f"| `{k}` | {_sem(k)} | {fl.get(k)!r} |" for k in FLAG_KEYS]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_report(records: dict[str, Any], failed: list[str], path: Path) -> None:
    tier_a_failed = [cid for cid in failed if records[cid]["tier"] == "A"]
    lines = [f"# Z014 harvest report ({dt.date.today().isoformat()})", ""]
    if tier_a_failed:
        lines += ["!!! TIER A FAILURES: " + ", ".join(tier_a_failed) + " !!!", ""]
    lines += [
        "| case | tier | calc | SH s/p1/p2/r | SF s/p1/p2/r | YF s/p1/p2/r | note |",
        "|---|---|---|---|---|---|---|",
    ]
    for cid, rec in records.items():
        e = rec.get("expect", {})
        r, y = e.get("results", {}), e.get("y", {})
        sh = "/".join(
            f"{r.get(f'ZPP[{i}].Flanke.SH'):.4g}"
            if isinstance(r.get(f"ZPP[{i}].Flanke.SH"), float)
            else "-"
            for i in range(4)
        )
        sf = "/".join(
            f"{r.get(f'ZPP[{i}].Fuss.SF'):.4g}"
            if isinstance(r.get(f"ZPP[{i}].Fuss.SF"), float)
            else "-"
            for i in range(4)
        )
        yf = "/".join(
            f"{y.get(f'ZPP[{i}].Fuss.YF'):.4g}"
            if isinstance(y.get(f"ZPP[{i}].Fuss.YF"), float)
            else "-"
            for i in range(4)
        )
        note = rec.get("tier_note", "")
        if cid in failed:
            note = "**FAILED** " + rec.get("error", "")[:120] + ("; " if note else "") + note
        lines.append(f"| {cid} | {rec['tier']} | {rec['calc']} | {sh} | {sf} | {yf} | {note} |")
    lines += ["", f"failed ({len(failed)}): {failed}", ""]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="KISSsoft 2026 Z014 golden harvester (pyffalo PlanetaryGear)"
    )
    ap.add_argument(
        "--repo",
        help="pyffalo repo root (default: worktree or env PYFFALO_ROOT; see DEFAULT_REPO)",
    )
    ap.add_argument(
        "--workdir", help="harvest scratch dir (default <repo>/tmp/ai-planetary-z14/harvest)"
    )
    ap.add_argument(
        "--trial",
        metavar="N",
        help="run only the first N cases, write %%TEMP%%/kisssoft_z14_trial_<N>.json",
    )
    ap.add_argument("--only", help="comma-separated case ids")
    ap.add_argument(
        "--timeout", type=float, default=120.0, help="per-case worker timeout in seconds"
    )
    ap.add_argument(
        "--discover",
        action="store_true",
        help="GetVar every variable on case 01 -> <workdir>/discovery_01.json",
    )
    ap.add_argument(
        "--keymap",
        action="store_true",
        help="regenerate <workdir>/key_map.md from the existing golden file",
    )
    ap.add_argument(
        "--allow-main",
        action="store_true",
        help="permit writing the golden into the main tree C:/pyffalo",
    )
    ap.add_argument("--worker", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.worker:
        return worker(args.worker)

    repo = repo_root(args.repo)
    if not args.allow_main and repo == MAIN_TREE.resolve():
        print(
            f"REFUSED: repo resolves to the main tree {repo}; pass --repo <worktree> "
            "(or --allow-main)",
            file=sys.stderr,
        )
        return 2
    golden = repo / GOLDEN_REL
    workdir = Path(args.workdir) if args.workdir else repo / "tmp/ai-planetary-z14/harvest"
    workdir.mkdir(parents=True, exist_ok=True)

    if args.keymap:
        write_keymap(
            json.loads(golden.read_text(encoding="utf-8"))["cases"], workdir / "key_map.md"
        )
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
        cases = cases[: int(args.trial)]
    vdir = workdir / "variants"
    vdir.mkdir(parents=True, exist_ok=True)
    # GetVar name list: whitelist + flags + every archive key of the official cases
    all_names = sorted(set(EXTRA_DISCOVERY_KEYS) | _archive_keys())
    print(
        f"repo={repo}\nworkdir={workdir}\ngetvar names={len(all_names)}\ncases={len(cases)}",
        flush=True,
    )

    if args.discover:
        res = run_case(CASES[0], workdir, all_names, args.timeout, vdir)
        if not res.get("ok"):
            print(f"discovery failed: {res.get('error')}")
            return 1
        got = {k: v for k, v in res["vars"].items() if v is not None}
        out = {
            "id": CASES[0]["id"],
            "calc": res["calc"],
            "message": res.get("message"),
            "timings": res["timings"],
            "n_requested": len(all_names),
            "n_nonnull": len(got),
            "vars": got,
            "missing": sorted(set(all_names) - set(got)),
        }
        (workdir / "discovery_01.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        n_ok = len(got)
        print(
            f"discovery: calc={res['calc']} nonnull={n_ok}/{len(all_names)} "
            f"timings={res['timings']}"
        )
        return 0

    records: dict[str, Any] = {}
    failed: list[str] = []
    version: dict[str, Any] | None = None
    t_all = time.time()
    for n, case in enumerate(cases, 1):
        print(f"[{n}/{len(cases)}] {case['id']} (tier {case['tier']}) ...", flush=True)
        res = run_case(case, workdir, all_names, args.timeout, vdir)
        version = version or res.get("kisssoft_version")
        fdict = (
            z12_dict(read_z12(Path(res["variant"])))
            if res.get("variant") and Path(res["variant"]).exists()
            else {}
        )
        rec = pick(res, case, fdict, repo)
        records[case["id"]] = rec
        state = "OK  " if rec["calc"] else "FAIL"
        line = (
            f"    {state} calc={rec['calc']} wall={res.get('wall')}s timings={res.get('timings')}"
        )
        if res.get("error"):
            line += f" error={res['error'][:300]}"
        print(line, flush=True)
        if not rec["calc"]:
            failed.append(case["id"])
    # Failed official cases (Tier A / B) block the golden; failed variants are skipped and reported.
    blocking = [cid for cid in failed if records[cid]["tier"] in REQUIRED_TIERS]
    skipped = [cid for cid in failed if records[cid]["tier"] not in REQUIRED_TIERS]
    golden_records = {cid: rec for cid, rec in records.items() if cid not in skipped}
    meta = {
        "date": dt.datetime.now().isoformat(timespec="seconds"),
        "progid": PROGID,
        "module": MODULE,
        "kisssoft_release": "2026",
        "kisssoft": version,
        "example_dir": str(KS_EX),
        "repo": str(repo),
        "n_cases": len(golden_records),
        "n_failed": len(failed),
        "failed": failed,
        "skipped": skipped,
        "seconds": round(time.time() - t_all, 1),
        "n_vars": len(all_names),
    }
    text = json.dumps(build_payload(golden_records, meta), ensure_ascii=False, indent=1)
    write_report(records, failed, workdir / "harvest_report.md")
    write_keymap(records, workdir / "key_map.md")
    if args.trial or args.only:
        out = (
            Path(os.environ.get("TEMP", str(workdir)))
            / f"kisssoft_z14_trial_{safe_name(args.only or args.trial)[:40]}.json"
        )
        out.write_text(text, encoding="utf-8")
        print(f"trial written: {out} ({len(text) / 1024:.0f} KB, {len(records)} cases)")
        return 0
    if blocking:
        (workdir / "kisssoft_z14_partial.json").write_text(text, encoding="utf-8")
        print("TIER A/B FAILURE(S): " + ", ".join(blocking), file=sys.stderr)
        print(
            "金样保持原样 (golden left untouched); partial result in "
            + str(workdir / "kisssoft_z14_partial.json"),
            file=sys.stderr,
        )
        return 1
    golden.parent.mkdir(parents=True, exist_ok=True)
    if golden.exists():
        bak = workdir / "kisssoft_z14.previous.json"
        bak.write_bytes(golden.read_bytes())
    golden.write_text(text, encoding="utf-8")
    kb = len(text) / 1024
    print(f"golden written: {golden} ({kb:.0f} KB, {len(golden_records)} cases, skipped={skipped})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
