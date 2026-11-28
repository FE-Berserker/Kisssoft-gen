"""Minimal RTF -> text for KISSsoft reports (ansi/cp1252 + \\uN escapes).

Skips destinations (fonttbl, colortbl, pict, header, footer, info, listtable,
generator, datastore) and their binary payloads. ``\\par`` -> newline, ``\\tab``
-> tab, ``\\'xx`` -> cp1252 char, ``\\uN?`` -> chr(N) (fallback char dropped).
"""

from __future__ import annotations

import re

_TOKEN = re.compile(
    r"\\([a-zA-Z]+)(-?\d+)? ?"  # control word + numeric arg
    r"|\\'([0-9a-fA-F]{2})"  # hex char
    r"|\\([^a-zA-Z])"  # escaped symbol (\{ \} \\ \~ etc.)
    r"|(\{)|(\})"  # groups
    r"|(\r\n|\r|\n|\t)"  # raw whitespace
    r"|([^\\{}]+)"  # literal text run (incl. CRLF which RTF ignores)
)

_SKIP_DESTS = {
    "fonttbl",
    "colortbl",
    "pict",
    "header",
    "footer",
    "headerl",
    "headerr",
    "headerf",
    "footerl",
    "footerr",
    "footerf",
    "info",
    "listtable",
    "listoverridetable",
    "generator",
    "datastore",
    "themedata",
    "colorschememapping",
    "latentstyles",
    "stylesheet",
    "rsidtbl",
    "xmlnstbl",
    "mmathPr",
}
_SYMBOL = {
    "{": "{",
    "}": "}",
    "\\": "\\",
    "~": "\u00a0",
    "_": "-",
    "-": "\u00ad",
    "*": "",  # \* marks an optional destination; group text is skipped when unknown
}


def _clean(lit: str) -> str:
    """RTF ignores raw newlines inside the stream."""
    return lit.replace("\r\n", "").replace("\r", "").replace("\n", "")


def rtf_to_text(data: bytes | str) -> str:
    text = data.decode("latin-1") if isinstance(data, bytes) else data
    out: list[str] = []
    stack: list[tuple[bool, bool]] = []  # (emit, is_ignored_destination)
    emit = True
    pending_u: int | None = None
    uc = 1
    skip_uc = 0
    for m in _TOKEN.finditer(text):
        word, arg, hx, sym, openg, closeg, ws, lit = m.groups()
        if pending_u is not None:
            # tokens right after \uN: skip ``uc`` fallback characters
            if lit is not None or hx is not None:
                n_fb = len(lit) if lit is not None else 1
                if n_fb >= skip_uc:
                    if lit is not None and emit:
                        keep = _clean(lit[skip_uc:])
                        if keep:
                            out.append(keep)
                    pending_u = None
                else:
                    skip_uc -= n_fb
                continue
            if sym is not None:
                pending_u = None
                continue
            pending_u = None  # control word / group ends the fallback run
        if lit is not None:
            if emit:
                out.append(_clean(lit))
            continue
        if word is not None:
            if word == "u":
                if emit:
                    n = int(arg or "0")
                    out.append(chr(n) if n >= 0 else chr(n + 65536))
                pending_u = n
                skip_uc = uc
                continue
            if word == "uc":
                uc = int(arg or "1")
                continue
            if word == "par" or word == "line":
                if emit:
                    out.append("\n")
            elif word == "tab":
                if emit:
                    out.append("\t")
            elif word == "emdash":
                if emit:
                    out.append("\u2014")
            elif word == "endash":
                if emit:
                    out.append("\u2013")
            elif word in ("lquote",):
                if emit:
                    out.append("\u2018")
            elif word in ("rquote",):
                if emit:
                    out.append("\u2019")
            elif word in ("ldblquote",):
                if emit:
                    out.append("\u201c")
            elif word in ("rdblquote",):
                if emit:
                    out.append("\u201d")
            elif word in ("bullet",):
                if emit:
                    out.append("\u2022")
            continue
        if hx is not None:
            if emit:
                out.append(bytes([int(hx, 16)]).decode("cp1252", errors="replace"))
            continue
        if sym is not None:
            if emit:
                out.append(_SYMBOL.get(sym, ""))
            continue
        if openg is not None:
            # lookahead: destination?
            nxt = text[m.end() : m.end() + 32]
            mm = re.match(r"\\([a-zA-Z]+)", nxt)
            dest = mm.group(1) if mm else ""
            ign = dest in _SKIP_DESTS or (dest == "*" and True)
            if dest == "*":
                # \*\xxx : unknown application destination -> skip whole group
                ign = True
            stack.append((emit, ign))
            if ign:
                emit = False
            continue
        if closeg is not None:
            if stack:
                e, _ign = stack.pop()
                emit = e
            continue
        if ws is not None:
            if emit and ws == "\t":
                out.append("\t")
            continue
    return "".join(out)


if __name__ == "__main__":
    import sys
    from pathlib import Path

    src = Path(sys.argv[1])
    txt = rtf_to_text(src.read_bytes())
    dst = src.with_suffix(".rtf.txt")
    dst.write_text(txt, encoding="utf-8")
    print(len(txt), "->", dst)
