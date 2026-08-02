#!/usr/bin/env python3
"""Generate src/mountnav/fields.py from addon/MountNavTelemetry/fields.lua.

The Lua field table is the single source of truth for the strip layout
(PROJECT.md §3.2). Run this after any change to fields.lua:

    python scripts/gen_fields.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LUA_PATH = ROOT / "addon" / "MountNavTelemetry" / "fields.lua"
OUT_PATH = ROOT / "src" / "mountnav" / "fields.py"

_NUM_EXPR = re.compile(r"^[\d\s.+\-*/()]+$")


def _num(expr: str) -> float:
    expr = expr.strip()
    if not _NUM_EXPR.match(expr):
        raise ValueError(f"unsafe numeric expression in fields.lua: {expr!r}")
    return float(eval(expr, {"__builtins__": {}}))  # arithmetic only, vetted above


def parse(lua: str) -> tuple[dict, list[dict]]:
    m = re.search(
        r"MountNavLayout\s*=\s*\{(.*?)\n\}", lua, re.DOTALL
    )
    if not m:
        sys.exit("MountNavLayout table not found in fields.lua")
    body = m.group(1)
    layout = {
        "block_px": int(_num(re.search(r"block_px\s*=\s*([^,]+)", body).group(1))),
        "cal_blocks": int(_num(re.search(r"cal_blocks\s*=\s*([^,]+)", body).group(1))),
        "magic": tuple(
            int(v)
            for v in re.search(r"magic\s*=\s*\{([^}]*)\}", body)
            .group(1)
            .replace(",", " ")
            .split()[:3]
        ),
    }

    m = re.search(r"MountNavFields\s*=\s*\{(.*)\n\}", lua, re.DOTALL)
    if not m:
        sys.exit("MountNavFields table not found in fields.lua")
    # entries may contain one nested { } (the flags list)
    entries = re.findall(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)?\}", m.group(1))

    fields = []
    for entry in entries:
        name = re.search(r'name\s*=\s*"(\w+)"', entry)
        if not name:
            continue
        bits = int(re.search(r"bits\s*=\s*(\d+)", entry).group(1))
        kind_m = re.search(r'kind\s*=\s*"(\w+)"', entry)
        kind = kind_m.group(1) if kind_m else "uint"
        scale_m = re.search(r"scale\s*=\s*([^,}]+)", entry)
        offset_m = re.search(r"offset\s*=\s*([^,}]+)", entry)
        flags_m = re.search(r"flags\s*=\s*\{([^}]*)\}", entry)
        fields.append(
            {
                "name": name.group(1),
                "bits": bits,
                "kind": kind,
                "scale": _num(scale_m.group(1)) if scale_m else 1.0,
                "offset": _num(offset_m.group(1)) if offset_m else 0.0,
                "flags": tuple(re.findall(r'"(\w+)"', flags_m.group(1)))
                if flags_m
                else (),
            }
        )
    if not fields:
        sys.exit("no field entries parsed from fields.lua")
    return layout, fields


def render(layout: dict, fields: list[dict]) -> str:
    payload_bits = sum(f["bits"] for f in fields)
    payload_nibbles = payload_bits // 4
    payload_blocks = -(-payload_nibbles // 3)
    total_blocks = 1 + layout["cal_blocks"] + payload_blocks + 1

    lines = [
        '"""Strip layout constants and field specs.',
        "",
        "GENERATED from addon/MountNavTelemetry/fields.lua by scripts/gen_fields.py.",
        "DO NOT EDIT BY HAND — edit fields.lua and regenerate (PROJECT.md §3.2).",
        '"""',
        "from dataclasses import dataclass",
        "",
        "",
        "@dataclass(frozen=True)",
        "class FieldSpec:",
        "    name: str",
        "    bits: int",
        "    kind: str            # uint | charges | flags",
        "    scale: float",
        "    offset: float",
        "    flags: tuple[str, ...]",
        "",
        "",
        "FIELDS: tuple[FieldSpec, ...] = (",
    ]
    for f in fields:
        lines.append(
            f'    FieldSpec("{f["name"]}", {f["bits"]}, "{f["kind"]}", '
            f'{f["scale"]!r}, {f["offset"]!r}, {f["flags"]!r}),'
        )
    lines += [
        ")",
        "",
        f"BLOCK_PX = {layout['block_px']}",
        f"CAL_BLOCKS = {layout['cal_blocks']}",
        f"MAGIC = {layout['magic']!r}",
        f"PAYLOAD_BITS = {payload_bits}",
        f"PAYLOAD_NIBBLES = {payload_nibbles}",
        f"PAYLOAD_BLOCKS = {payload_blocks}",
        f"TOTAL_BLOCKS = {total_blocks}",
        f"STRIP_WIDTH_PX = {total_blocks * layout['block_px']}",
        f"STRIP_HEIGHT_PX = {layout['block_px']}",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    layout, fields = parse(LUA_PATH.read_text())
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(render(layout, fields))
    print(f"wrote {OUT_PATH.relative_to(ROOT)}: "
          f"{len(fields)} fields, {sum(f['bits'] for f in fields)} payload bits")


if __name__ == "__main__":
    main()