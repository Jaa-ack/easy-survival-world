#!/usr/bin/env python3
"""
Build and verify the Minecraft Education Edition Behavior Pack (.mcpack)
and ready-to-import World Archive (.mcworld) for Easy Survival World.

Zero external dependencies (Python 3 standard library only).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import struct
import sys
import uuid
import zipfile
import zlib
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BP_DIR = PROJECT_ROOT / "behavior_pack"
DIST_DIR = PROJECT_ROOT / "dist"
DEFAULT_BASE_WORLD = PROJECT_ROOT / "base.mcworld"
BP_EMBED_FOLDER_NAME = "easy_survival_world"
LEGACY_BP_FOLDER_NAMES = {"easy_exploration_survival", "easy_survival_world"}
DEFAULT_WORLD_NAME = "輕鬆生存世界"

# Canonical Bedrock enchantment max levels (vanilla legal limits)
BEDROCK_ENCHANT_MAX_LEVELS = {
    "aqua_affinity": 1,
    "bane_of_arthropods": 5,
    "binding": 1,
    "blast_protection": 4,
    "breach": 4,
    "channeling": 1,
    "density": 5,
    "depth_strider": 3,
    "efficiency": 5,
    "feather_falling": 4,
    "fire_aspect": 2,
    "fire_protection": 4,
    "flame": 1,
    "fortune": 3,
    "frost_walker": 2,
    "impaling": 5,
    "infinity": 1,
    "knockback": 2,
    "looting": 3,
    "loyalty": 3,
    "luck_of_the_sea": 3,
    "lure": 3,
    "mending": 1,
    "multishot": 1,
    "piercing": 4,
    "power": 5,
    "projectile_protection": 4,
    "protection": 4,
    "punch": 2,
    "quick_charge": 3,
    "respiration": 3,
    "riptide": 3,
    "sharpness": 5,
    "silk_touch": 1,
    "smite": 5,
    "soul_speed": 3,
    "swift_sneak": 3,
    "thorns": 3,
    "unbreaking": 3,
    "vanishing": 1,
    "wind_burst": 3,
}

# ---------------------------------------------------------------------------
# Minimal PNG generator for behavior_pack/pack_icon.png (256x256 RGBA)
# ---------------------------------------------------------------------------

def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def generate_pack_icon(output_path: Path, size: int = 256) -> None:
    """Create a crisp 256x256 pixel-art Netherite-and-Emerald emblem PNG."""
    grid = 16
    scale = size // grid

    # Color palette (R, G, B, A)
    C_BG_TOP = (24, 38, 52, 255)
    C_BG_BOT = (16, 24, 34, 255)
    C_BORDER = (68, 60, 68, 255)
    C_NETH_DARK = (52, 46, 52, 255)
    C_NETH_MID = (78, 70, 78, 255)
    C_NETH_LIGHT = (118, 108, 118, 255)
    C_ENCHANT = (168, 118, 248, 255)
    C_EMERALD = (42, 214, 120, 255)
    C_EMERALD_HI = (140, 248, 184, 255)
    C_GOLD = (248, 206, 72, 255)

    # 16x16 pixel art: enchanted Netherite shield emblem with emerald heart & star
    art = [
        "................",
        ".BBBBBBBBBBBBBB.",
        ".B............B.",
        ".B..NNEEEENN..B.",
        ".B.NLLMMMMLLN.B.",
        ".B.NLMGGGGMLN.B.",
        ".B.NLMGHHGMLN.B.",
        ".B.NLMGGGGMLN.B.",
        ".B.NLMGGGGMLN.B.",
        ".B..NLMGGMLN..B.",
        ".B..NNLMMLNN..B.",
        ".B...NNMMNN...B.",
        ".B....NNNN....B.",
        ".B..*......*..B.",
        ".BBBBBBBBBBBBBB.",
        "................",
    ]
    palette = {
        "B": C_BORDER,
        "N": C_NETH_DARK,
        "M": C_NETH_MID,
        "L": C_NETH_LIGHT,
        "E": C_ENCHANT,
        "G": C_EMERALD,
        "H": C_EMERALD_HI,
        "*": C_GOLD,
    }

    rows = []
    for y in range(size):
        gy = y // scale
        row = bytearray([0])  # PNG filter type 0 (None)
        for x in range(size):
            gx = x // scale
            ch = art[gy][gx]
            if ch in palette:
                rgba = palette[ch]
            else:
                t = y / max(1, size - 1)
                rgba = (
                    int(C_BG_TOP[0] * (1 - t) + C_BG_BOT[0] * t),
                    int(C_BG_TOP[1] * (1 - t) + C_BG_BOT[1] * t),
                    int(C_BG_TOP[2] * (1 - t) + C_BG_BOT[2] * t),
                    255,
                )
            row.extend(rgba)
        rows.append(bytes(row))

    raw_data = b"".join(rows)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(raw_data, level=9))
        + _png_chunk(b"IEND", b"")
    )
    output_path.write_bytes(png_bytes)


# ---------------------------------------------------------------------------
# Exact-round-trip Little-Endian Bedrock NBT parser & serializer for level.dat
# ---------------------------------------------------------------------------

TAG_END = 0
TAG_BYTE = 1
TAG_SHORT = 2
TAG_INT = 3
TAG_LONG = 4
TAG_FLOAT = 5
TAG_DOUBLE = 6
TAG_BYTE_ARRAY = 7
TAG_STRING = 8
TAG_LIST = 9
TAG_COMPOUND = 10
TAG_INT_ARRAY = 11
TAG_LONG_ARRAY = 12


class NbtNode:
    """Preserves exact Bedrock NBT tag type and raw/structured value for bit-exact round-trips."""

    def __init__(self, tag_type: int, value: Any, elem_type: int | None = None):
        self.tag_type = tag_type
        self.value = value
        self.elem_type = elem_type  # Only used for TAG_LIST


def _read_exact(buf: io.BytesIO, n: int) -> bytes:
    data = buf.read(n)
    if len(data) != n:
        raise ValueError(f"Unexpected EOF in NBT stream (wanted {n}, got {len(data)})")
    return data


def _read_nbt_string(buf: io.BytesIO) -> bytes:
    (length,) = struct.unpack("<H", _read_exact(buf, 2))
    return _read_exact(buf, length)


def _read_nbt_payload(buf: io.BytesIO, tag_type: int) -> NbtNode:
    if tag_type == TAG_BYTE:
        return NbtNode(TAG_BYTE, struct.unpack("<b", _read_exact(buf, 1))[0])
    if tag_type == TAG_SHORT:
        return NbtNode(TAG_SHORT, struct.unpack("<h", _read_exact(buf, 2))[0])
    if tag_type == TAG_INT:
        return NbtNode(TAG_INT, struct.unpack("<i", _read_exact(buf, 4))[0])
    if tag_type == TAG_LONG:
        return NbtNode(TAG_LONG, struct.unpack("<q", _read_exact(buf, 8))[0])
    if tag_type == TAG_FLOAT:
        return NbtNode(TAG_FLOAT, _read_exact(buf, 4))  # Keep raw IEEE-754 bytes for bit-exactness
    if tag_type == TAG_DOUBLE:
        return NbtNode(TAG_DOUBLE, _read_exact(buf, 8))  # Keep raw IEEE-754 bytes for bit-exactness
    if tag_type == TAG_BYTE_ARRAY:
        (length,) = struct.unpack("<i", _read_exact(buf, 4))
        return NbtNode(TAG_BYTE_ARRAY, _read_exact(buf, length))
    if tag_type == TAG_STRING:
        return NbtNode(TAG_STRING, _read_nbt_string(buf))
    if tag_type == TAG_LIST:
        (elem_type,) = struct.unpack("<B", _read_exact(buf, 1))
        (length,) = struct.unpack("<i", _read_exact(buf, 4))
        items = [_read_nbt_payload(buf, elem_type) for _ in range(length)]
        return NbtNode(TAG_LIST, items, elem_type=elem_type)
    if tag_type == TAG_COMPOUND:
        entries: list[tuple[bytes, NbtNode]] = []
        while True:
            (child_type,) = struct.unpack("<B", _read_exact(buf, 1))
            if child_type == TAG_END:
                break
            name = _read_nbt_string(buf)
            entries.append((name, _read_nbt_payload(buf, child_type)))
        return NbtNode(TAG_COMPOUND, entries)
    if tag_type == TAG_INT_ARRAY:
        (length,) = struct.unpack("<i", _read_exact(buf, 4))
        return NbtNode(TAG_INT_ARRAY, _read_exact(buf, length * 4))
    if tag_type == TAG_LONG_ARRAY:
        (length,) = struct.unpack("<i", _read_exact(buf, 4))
        return NbtNode(TAG_LONG_ARRAY, _read_exact(buf, length * 8))
    raise ValueError(f"Unsupported NBT tag type: {tag_type}")


def _write_nbt_string(out: io.BytesIO, raw_str: bytes) -> None:
    out.write(struct.pack("<H", len(raw_str)))
    out.write(raw_str)


def _write_nbt_payload(out: io.BytesIO, node: NbtNode) -> None:
    t = node.tag_type
    if t == TAG_BYTE:
        out.write(struct.pack("<b", node.value))
    elif t == TAG_SHORT:
        out.write(struct.pack("<h", node.value))
    elif t == TAG_INT:
        out.write(struct.pack("<i", node.value))
    elif t == TAG_LONG:
        out.write(struct.pack("<q", node.value))
    elif t in (TAG_FLOAT, TAG_DOUBLE):
        out.write(node.value)
    elif t == TAG_BYTE_ARRAY:
        out.write(struct.pack("<i", len(node.value)))
        out.write(node.value)
    elif t == TAG_STRING:
        _write_nbt_string(out, node.value)
    elif t == TAG_LIST:
        assert node.elem_type is not None
        out.write(struct.pack("<B", node.elem_type))
        out.write(struct.pack("<i", len(node.value)))
        for item in node.value:
            _write_nbt_payload(out, item)
    elif t == TAG_COMPOUND:
        for name, child in node.value:
            out.write(struct.pack("<B", child.tag_type))
            _write_nbt_string(out, name)
            _write_nbt_payload(out, child)
        out.write(struct.pack("<B", TAG_END))
    elif t == TAG_INT_ARRAY:
        out.write(struct.pack("<i", len(node.value) // 4))
        out.write(node.value)
    elif t == TAG_LONG_ARRAY:
        out.write(struct.pack("<i", len(node.value) // 8))
        out.write(node.value)
    else:
        raise ValueError(f"Unsupported NBT tag type: {t}")


def parse_level_dat(raw_bytes: bytes) -> tuple[int, bytes, NbtNode]:
    storage_version, payload_len = struct.unpack("<II", raw_bytes[:8])
    payload = raw_bytes[8:]
    if len(payload) != payload_len:
        raise ValueError(
            f"level.dat payload length mismatch: header={payload_len}, actual={len(payload)}"
        )
    buf = io.BytesIO(payload)
    (root_type,) = struct.unpack("<B", _read_exact(buf, 1))
    if root_type != TAG_COMPOUND:
        raise ValueError(f"Expected root TAG_COMPOUND (10), got {root_type}")
    root_name = _read_nbt_string(buf)
    root_node = _read_nbt_payload(buf, root_type)
    if buf.tell() != len(payload):
        raise ValueError(
            f"Trailing unparsed bytes in level.dat: parsed={buf.tell()}, total={len(payload)}"
        )
    return storage_version, root_name, root_node


def serialize_level_dat(storage_version: int, root_name: bytes, root_node: NbtNode) -> bytes:
    out = io.BytesIO()
    out.write(struct.pack("<B", root_node.tag_type))
    _write_nbt_string(out, root_name)
    _write_nbt_payload(out, root_node)
    payload = out.getvalue()
    header = struct.pack("<II", storage_version, len(payload))
    return header + payload


def level_dat_get_map(root_node: NbtNode) -> dict[str, NbtNode]:
    return {k.decode("utf-8"): v for k, v in root_node.value}


def _serialize_node_bytes(node: NbtNode) -> bytes:
    buf = io.BytesIO()
    buf.write(struct.pack("<B", node.tag_type))
    _write_nbt_payload(buf, node)
    return buf.getvalue()


def patch_level_dat_safe(raw_bytes: bytes, updates: dict[str, Any]) -> bytes:
    """
    Parse level.dat, prove bit-exact round-trip before modifying anything,
    then update only existing named fields and verify every untouched field
    (including compounds and lists) remains bit-for-bit identical.
    """
    storage_version, root_name, root_node = parse_level_dat(raw_bytes)
    roundtrip = serialize_level_dat(storage_version, root_name, root_node)
    if hashlib.sha256(roundtrip).digest() != hashlib.sha256(raw_bytes).digest():
        raise RuntimeError("level.dat bit-exact round-trip check FAILED; aborting patch!")

    original_snapshot = {
        k: _serialize_node_bytes(v) for k, v in level_dat_get_map(root_node).items()
    }

    applied = set()
    for name_bytes, node in root_node.value:
        key = name_bytes.decode("utf-8")
        if key in updates:
            new_val = updates[key]
            if node.tag_type == TAG_BYTE:
                if not isinstance(new_val, int) or new_val not in (0, 1):
                    raise ValueError(f"Invalid byte value for {key}: {new_val!r}")
                node.value = new_val
            elif node.tag_type == TAG_INT:
                if not isinstance(new_val, int):
                    raise ValueError(f"Invalid int value for {key}: {new_val!r}")
                node.value = new_val
            elif node.tag_type == TAG_STRING:
                if not isinstance(new_val, str):
                    raise ValueError(f"Invalid string value for {key}: {new_val!r}")
                node.value = new_val.encode("utf-8")
            else:
                raise ValueError(f"Refusing to patch unsupported tag type {node.tag_type} for {key}")
            applied.add(key)

    missing = set(updates.keys()) - applied
    if missing:
        raise ValueError(f"Expected fields not found in level.dat: {sorted(missing)}")

    patched_bytes = serialize_level_dat(storage_version, root_name, root_node)

    # Re-parse patched bytes to verify integrity & guarantee zero unintended mutations
    v2, rn2, node2 = parse_level_dat(patched_bytes)
    assert v2 == storage_version and rn2 == root_name
    patched_map = level_dat_get_map(node2)
    assert set(patched_map.keys()) == set(original_snapshot.keys()), "Root key set changed!"
    for key, orig_serialized in original_snapshot.items():
        if key not in updates:
            assert _serialize_node_bytes(patched_map[key]) == orig_serialized, (
                f"Untouched field {key} unexpectedly changed!"
            )

    return patched_bytes


# ---------------------------------------------------------------------------
# Behavior pack validation
# ---------------------------------------------------------------------------

def validate_behavior_pack(bp_dir: Path) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []

    manifest_path = bp_dir / "manifest.json"
    if not manifest_path.is_file():
        return {}, [f"Missing {manifest_path}"]

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {}, [f"Invalid JSON in manifest.json: {exc}"]

    if manifest.get("format_version") != 2:
        errors.append(f"manifest.json format_version must be 2, got {manifest.get('format_version')!r}")

    header = manifest.get("header", {})
    seen_uuids: set[str] = set()
    for label, u in [("header.uuid", header.get("uuid"))]:
        try:
            parsed = uuid.UUID(str(u))
            if parsed.version != 4:
                errors.append(f"{label} should be UUID v4: {u}")
            seen_uuids.add(str(parsed))
        except Exception:
            errors.append(f"Invalid UUID for {label}: {u!r}")

    min_ver = header.get("min_engine_version")
    if not (isinstance(min_ver, list) and len(min_ver) == 3 and tuple(min_ver) >= (1, 19, 50)):
        errors.append(f"min_engine_version must be >= [1, 19, 50] for modern execute syntax, got {min_ver!r}")

    modules = manifest.get("modules", [])
    if not modules or not any(m.get("type") == "data" for m in modules):
        errors.append("manifest.json must declare a module of type 'data'")
    for idx, mod in enumerate(modules):
        u = mod.get("uuid")
        try:
            parsed = uuid.UUID(str(u))
            if str(parsed) in seen_uuids:
                errors.append(f"Duplicate UUID in modules[{idx}]: {u}")
            seen_uuids.add(str(parsed))
        except Exception:
            errors.append(f"Invalid UUID in modules[{idx}]: {u!r}")

    # Validate pack_icon.png
    icon_path = bp_dir / "pack_icon.png"
    if not icon_path.is_file():
        errors.append("Missing behavior_pack/pack_icon.png")
    else:
        icon_bytes = icon_path.read_bytes()
        if not icon_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            errors.append("pack_icon.png is not a valid PNG file")

    # Validate tick.json
    functions_dir = bp_dir / "functions"
    tick_path = functions_dir / "tick.json"
    if not tick_path.is_file():
        errors.append("Missing functions/tick.json")
        tick_values: list[str] = []
    else:
        try:
            tick_data = json.loads(tick_path.read_text(encoding="utf-8"))
            tick_values = tick_data.get("values", [])
            if not isinstance(tick_values, list) or not tick_values:
                errors.append("tick.json must have a non-empty 'values' list")
            for entry in tick_values:
                if entry.endswith(".mcfunction"):
                    errors.append(f"tick.json entry must omit .mcfunction extension: {entry!r}")
                target = functions_dir / f"{entry}.mcfunction"
                if not target.is_file():
                    errors.append(f"tick.json references missing function file: {target}")
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid JSON in tick.json: {exc}")
            tick_values = []

    # Validate all .mcfunction files
    mcfunction_files = sorted(functions_dir.rglob("*.mcfunction"))
    if not mcfunction_files:
        errors.append("No .mcfunction files found under behavior_pack/functions/")

    func_ref_re = re.compile(r"\bfunction\s+([a-z0-9_/-]+)")
    loot_ref_re = re.compile(r'\bloot\s+give\s+\S+\s+loot\s+"([^"]+)"')
    struct_ref_re = re.compile(r'\bstructure\s+load\s+"?([a-z0-9_]+):([a-z0-9_/-]+)"?')
    unquoted_hash_re = re.compile(r'(?:^|\s)#[A-Za-z0-9_]+')
    banned_tokens = ["red_bed", "sweeping_edge"]

    for fn_path in mcfunction_files:
        raw = fn_path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            errors.append(f"{fn_path.name} contains UTF-8 BOM (must be UTF-8 without BOM)")
        if b"\r\n" in raw:
            errors.append(f"{fn_path.name} contains CRLF line endings (use LF)")
        text = raw.decode("utf-8")
        rel = fn_path.relative_to(functions_dir)

        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("/"):
                errors.append(f"{rel}:{lineno}: command must NOT start with '/': {stripped}")
            # Reject unquoted '#' tokens in commands (causes Bedrock FunctionManager syntax error)
            # Strip quoted strings first so '#' inside tellraw/JSON text isn't flagged
            unquoted_part = re.sub(r'"(?:\\.|[^"\\])*"', '""', stripped)
            if unquoted_hash_re.search(unquoted_part):
                errors.append(
                    f"{rel}:{lineno}: unquoted '#' fake-player/comment token breaks Bedrock execute/function parser: {stripped}"
                )
            for bad in banned_tokens:
                if bad in stripped:
                    errors.append(f"{rel}:{lineno}: Java-only identifier '{bad}' found in Bedrock command")
            # Ensure main tick function never directly calls effect regeneration unconditionally
            if str(rel) == "easy_survival/main.mcfunction" and "effect " in stripped:
                errors.append(f"{rel}:{lineno}: main tick loop must not run /effect every tick (resets regeneration timer)")
            for m in func_ref_re.finditer(stripped):
                ref = m.group(1)
                if not (functions_dir / f"{ref}.mcfunction").is_file():
                    errors.append(f"{rel}:{lineno}: referenced function '{ref}' does not exist")
            for m in loot_ref_re.finditer(stripped):
                loot_ref = m.group(1)
                if loot_ref.startswith("loot_tables/") or loot_ref.endswith(".json"):
                    errors.append(
                        f"{rel}:{lineno}: /loot path must omit 'loot_tables/' prefix and '.json' suffix: {loot_ref!r}"
                    )
                loot_file = bp_dir / "loot_tables" / f"{loot_ref}.json"
                if not loot_file.is_file():
                    errors.append(f"{rel}:{lineno}: referenced loot table missing: {loot_file}")
            for m in struct_ref_re.finditer(stripped):
                s_ns, s_name = m.group(1), m.group(2)
                struct_file = bp_dir / "structures" / s_ns / f"{s_name}.mcstructure"
                if not struct_file.is_file():
                    errors.append(f"{rel}:{lineno}: referenced structure missing: {struct_file}")
            # Verify user requirement: never silence command outputs or modify mobgriefing
            lowered = stripped.lower()
            if "commandblockoutput" in lowered or "sendcommandfeedback" in lowered:
                errors.append(f"{rel}:{lineno}: must not silence command feedback per user requirement")
            if "mobgriefing" in lowered:
                errors.append(f"{rel}:{lineno}: must not modify mobgriefing per user requirement")

    # Validate loot tables
    loot_dir = bp_dir / "loot_tables"
    for lt_path in sorted(loot_dir.rglob("*.json")):
        try:
            lt_data = json.loads(lt_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid JSON in {lt_path}: {exc}")
            continue

        pools = lt_data.get("pools")
        if not isinstance(pools, list) or not pools:
            errors.append(f"{lt_path.name}: must define non-empty 'pools' array")
            continue

        for p_idx, pool in enumerate(pools):
            if pool.get("rolls") != 1:
                errors.append(f"{lt_path.name} pool[{p_idx}]: expected rolls=1")
            entries = pool.get("entries", [])
            if len(entries) != 1:
                errors.append(f"{lt_path.name} pool[{p_idx}]: expected 1 guaranteed entry per pool, got {len(entries)}")
            for entry in entries:
                for fn in entry.get("functions", []):
                    if fn.get("function") == "specific_enchants":
                        for ench in fn.get("enchants", []):
                            eid = ench.get("id")
                            lvl = ench.get("level")
                            if eid not in BEDROCK_ENCHANT_MAX_LEVELS:
                                errors.append(f"{lt_path.name} pool[{p_idx}]: invalid Bedrock enchantment id '{eid}'")
                            else:
                                max_lvl = BEDROCK_ENCHANT_MAX_LEVELS[eid]
                                if not (isinstance(lvl, list) and len(lvl) == 2 and lvl[0] == lvl[1]):
                                    errors.append(
                                        f"{lt_path.name} pool[{p_idx}] enchant '{eid}': use [N, N] level array to avoid Bedrock integer level bug, got {lvl!r}"
                                    )
                                elif not (1 <= lvl[0] <= max_lvl):
                                    errors.append(
                                        f"{lt_path.name} pool[{p_idx}] enchant '{eid}': level {lvl[0]} exceeds vanilla max {max_lvl}"
                                    )

    # Validate .mcstructure files (binary Bedrock NBT + lodestone_compass payload)
    struct_dir = bp_dir / "structures"
    if struct_dir.is_dir():
        for st_path in sorted(struct_dir.rglob("*.mcstructure")):
            try:
                raw_st = st_path.read_bytes()
                buf = io.BytesIO(raw_st)
                (rt,) = struct.unpack("<B", _read_exact(buf, 1))
                if rt != TAG_COMPOUND:
                    errors.append(f"{st_path.name}: root tag must be TAG_COMPOUND, got {rt}")
                    continue
                _ = _read_nbt_string(buf)
                root_st = _read_nbt_payload(buf, rt)
                if buf.tell() != len(raw_st):
                    errors.append(f"{st_path.name}: trailing unparsed bytes")
                    continue
                smap = {k.decode("utf-8"): v for k, v in root_st.value}
                if smap.get("format_version") is None or smap["format_version"].value != 1:
                    errors.append(f"{st_path.name}: expected format_version=1")
                inner = {k.decode("utf-8"): v for k, v in smap["structure"].value}
                ents = inner["entities"].value
                if len(ents) != 1:
                    errors.append(f"{st_path.name}: expected 1 item entity, got {len(ents)}")
                    continue
                emap = {k.decode("utf-8"): v for k, v in ents[0].value}
                if emap["identifier"].value != b"minecraft:item":
                    errors.append(f"{st_path.name}: entity must be minecraft:item")
                if emap.get("PortalCooldown") is None or emap["PortalCooldown"].value < 100:
                    errors.append(f"{st_path.name}: PortalCooldown should be >= 100 ticks")
                imap = {k.decode("utf-8"): v for k, v in emap["Item"].value}
                if imap["Name"].value != b"minecraft:lodestone_compass":
                    errors.append(f"{st_path.name}: item must be minecraft:lodestone_compass")
                tmap = {k.decode("utf-8"): v for k, v in imap["tag"].value}
                if "trackingHandle" not in tmap or tmap["trackingHandle"].tag_type != TAG_INT:
                    errors.append(f"{st_path.name}: missing TAG_INT trackingHandle")
                dmap = {k.decode("utf-8"): v for k, v in tmap["display"].value}
                if not dmap.get("Name") or not dmap["Name"].value:
                    errors.append(f"{st_path.name}: missing custom display.Name")
            except Exception as exc:
                errors.append(f"{st_path.name}: invalid .mcstructure NBT: {exc}")

    return manifest, errors


# ---------------------------------------------------------------------------
# Packaging (.mcpack and .mcworld)
# ---------------------------------------------------------------------------

def build_mcpack(bp_dir: Path, out_mcpack: Path) -> None:
    out_mcpack.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_mcpack, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(bp_dir.rglob("*")):
            if file_path.is_file() and not file_path.name.startswith("."):
                arcname = file_path.relative_to(bp_dir).as_posix()
                zf.write(file_path, arcname)


def build_mcworld(
    base_world: Path,
    bp_dir: Path,
    manifest: dict[str, Any],
    out_mcworld: Path,
    world_name: str,
) -> None:
    if not base_world.is_file():
        raise FileNotFoundError(f"Base world archive not found: {base_world}")

    out_mcworld.parent.mkdir(parents=True, exist_ok=True)
    header = manifest["header"]
    pack_uuid = header["uuid"]
    pack_version = header["version"]
    pack_name = header["name"]

    with zipfile.ZipFile(base_world, "r") as src:
        names = set(src.namelist())
        for req in ("level.dat", "levelname.txt", "db/CURRENT"):
            if req not in names:
                raise ValueError(f"Invalid base.mcworld: missing required file '{req}'")

        # Read and safely patch level.dat (only keepinventory, showcoordinates, LevelName)
        orig_level_dat = src.read("level.dat")
        patched_level_dat = patch_level_dat_safe(
            orig_level_dat,
            {
                "keepinventory": 1,
                "showcoordinates": 1,
                "LevelName": world_name,
            },
        )

        # Merge active behavior pack registry
        existing_bp_list: list[dict[str, Any]] = []
        if "world_behavior_packs.json" in names:
            try:
                existing_bp_list = json.loads(src.read("world_behavior_packs.json").decode("utf-8"))
            except json.JSONDecodeError:
                existing_bp_list = []
        existing_bp_list = [p for p in existing_bp_list if p.get("pack_id") != pack_uuid]
        existing_bp_list.insert(0, {"pack_id": pack_uuid, "version": pack_version})

        # Merge behavior pack history registry
        existing_history: dict[str, Any] = {"packs": []}
        if "world_behavior_pack_history.json" in names:
            try:
                existing_history = json.loads(
                    src.read("world_behavior_pack_history.json").decode("utf-8")
                )
            except json.JSONDecodeError:
                existing_history = {"packs": []}
        hist_packs = [p for p in existing_history.get("packs", []) if p.get("uuid") != pack_uuid]
        hist_packs.insert(
            0,
            {
                "can_be_redownloaded": False,
                "name": {"en_US": pack_name},
                "uuid": pack_uuid,
                "version": pack_version,
            },
        )
        existing_history["packs"] = hist_packs

        skip_from_src = {
            "level.dat",
            "levelname.txt",
            "world_behavior_packs.json",
            "world_behavior_pack_history.json",
        }

        with zipfile.ZipFile(out_mcworld, "w", compression=zipfile.ZIP_DEFLATED) as dst:
            # 1. Copy all original world files untouched (db/, world_icon.jpeg, etc.)
            for info in src.infolist():
                if info.filename in skip_from_src:
                    continue
                if any(info.filename.startswith(f"behavior_packs/{old}/") for old in LEGACY_BP_FOLDER_NAMES):
                    continue
                dst.writestr(info.filename, src.read(info.filename))

            # 2. Write safely patched level.dat and updated levelname.txt
            dst.writestr("level.dat", patched_level_dat)
            dst.writestr("levelname.txt", world_name.encode("utf-8"))

            # 3. Write behavior pack registrations
            dst.writestr(
                "world_behavior_packs.json",
                (json.dumps(existing_bp_list, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
            )
            dst.writestr(
                "world_behavior_pack_history.json",
                (json.dumps(existing_history, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
            )

            # 4. Embed behavior pack files
            for file_path in sorted(bp_dir.rglob("*")):
                if file_path.is_file() and not file_path.name.startswith("."):
                    arcname = (
                        f"behavior_packs/{BP_EMBED_FOLDER_NAME}/"
                        + file_path.relative_to(bp_dir).as_posix()
                    )
                    dst.write(file_path, arcname)


def build_mcworld_from_dir(
    world_dir: Path,
    bp_dir: Path,
    manifest: dict[str, Any],
    out_mcworld: Path,
    world_name: str,
) -> None:
    """Package a cleanly saved local Minecraft Education world directory into a verified .mcworld."""
    if not world_dir.is_dir():
        raise FileNotFoundError(f"World directory not found: {world_dir}")
    for req in ("level.dat", "levelname.txt", "db/CURRENT"):
        if not (world_dir / req).is_file():
            raise ValueError(f"Invalid world directory {world_dir}: missing '{req}'")

    out_mcworld.parent.mkdir(parents=True, exist_ok=True)
    header = manifest["header"]
    pack_uuid = header["uuid"]
    pack_version = header["version"]
    pack_name = header["name"]

    orig_level_dat = (world_dir / "level.dat").read_bytes()
    patched_level_dat = patch_level_dat_safe(
        orig_level_dat,
        {
            "GameType": 0,
            "Difficulty": 1,
            "commandsEnabled": 1,
            "cheatsEnabled": 1,
            "keepinventory": 1,
            "showcoordinates": 1,
            "pvp": 1,
            "mobgriefing": 1,
            "commandblockoutput": 1,
            "sendcommandfeedback": 1,
            "playerssleepingpercentage": 1,
            "LevelName": world_name,
        },
    )

    wbp_path = world_dir / "world_behavior_packs.json"
    existing_bp_list: list[dict[str, Any]] = []
    if wbp_path.is_file():
        try:
            existing_bp_list = json.loads(wbp_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing_bp_list = []
    existing_bp_list = [p for p in existing_bp_list if p.get("pack_id") != pack_uuid]
    existing_bp_list.insert(0, {"pack_id": pack_uuid, "version": pack_version})

    hist_path = world_dir / "world_behavior_pack_history.json"
    existing_history: dict[str, Any] = {"packs": []}
    if hist_path.is_file():
        try:
            existing_history = json.loads(hist_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing_history = {"packs": []}
    hist_packs = [p for p in existing_history.get("packs", []) if p.get("uuid") != pack_uuid]
    hist_packs.insert(
        0,
        {
            "can_be_redownloaded": False,
            "name": {"en_US": pack_name},
            "uuid": pack_uuid,
            "version": pack_version,
        },
    )
    existing_history["packs"] = hist_packs

    skip_exact = {
        "level.dat",
        "level.dat_old",
        "levelname.txt",
        "world_behavior_packs.json",
        "world_behavior_pack_history.json",
        "db/LOCK",
        "db/LOG",
        "db/LOG.old",
    }

    with zipfile.ZipFile(out_mcworld, "w", compression=zipfile.ZIP_DEFLATED) as dst:
        for file_path in sorted(world_dir.rglob("*")):
            if not file_path.is_file() or file_path.name.startswith("."):
                continue
            rel = file_path.relative_to(world_dir).as_posix()
            if rel in skip_exact:
                continue
            if any(rel.startswith(f"behavior_packs/{old}/") for old in LEGACY_BP_FOLDER_NAMES):
                continue
            dst.write(file_path, rel)

        dst.writestr("level.dat", patched_level_dat)
        dst.writestr("levelname.txt", world_name.encode("utf-8"))
        dst.writestr(
            "world_behavior_packs.json",
            (json.dumps(existing_bp_list, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
        )
        dst.writestr(
            "world_behavior_pack_history.json",
            (json.dumps(existing_history, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
        )

        for file_path in sorted(bp_dir.rglob("*")):
            if file_path.is_file() and not file_path.name.startswith("."):
                arcname = (
                    f"behavior_packs/{BP_EMBED_FOLDER_NAME}/"
                    + file_path.relative_to(bp_dir).as_posix()
                )
                dst.write(file_path, arcname)


def verify_archives(
    out_mcpack: Path,
    out_mcworld: Path | None,
    manifest: dict[str, Any],
    world_name: str,
) -> list[str]:
    errors: list[str] = []
    expected_uuid = manifest["header"]["uuid"]
    expected_ver = manifest["header"]["version"]

    # Verify .mcpack
    with zipfile.ZipFile(out_mcpack, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            errors.append(f".mcpack CRC failure on member: {bad}")
        names = set(zf.namelist())
        for req in (
            "manifest.json",
            "pack_icon.png",
            "functions/tick.json",
            "functions/easy_survival/main.mcfunction",
            "functions/easy_survival/give_starter_kit.mcfunction",
            "functions/easy_survival/on_enter_nether.mcfunction",
            "loot_tables/easy_survival/starter_kit.json",
            "structures/easy_survival/compass_ow_portal.mcstructure",
            "structures/easy_survival/compass_sh_portal.mcstructure",
            "structures/easy_survival/compass_fortress.mcstructure",
            "structures/easy_survival/compass_bastion.mcstructure",
        ):
            if req not in names:
                errors.append(f".mcpack missing required root entry: {req}")

    # Verify .mcworld
    if out_mcworld and out_mcworld.is_file():
        with zipfile.ZipFile(out_mcworld, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                errors.append(f".mcworld CRC failure on member: {bad}")
            names = set(zf.namelist())
            bp_manifest_entry = f"behavior_packs/{BP_EMBED_FOLDER_NAME}/manifest.json"
            for req in (
                "level.dat",
                "levelname.txt",
                "db/CURRENT",
                "world_behavior_packs.json",
                "world_behavior_pack_history.json",
                bp_manifest_entry,
                f"behavior_packs/{BP_EMBED_FOLDER_NAME}/functions/easy_survival/on_enter_nether.mcfunction",
                f"behavior_packs/{BP_EMBED_FOLDER_NAME}/loot_tables/easy_survival/starter_kit.json",
                f"behavior_packs/{BP_EMBED_FOLDER_NAME}/structures/easy_survival/compass_ow_portal.mcstructure",
                f"behavior_packs/{BP_EMBED_FOLDER_NAME}/structures/easy_survival/compass_sh_portal.mcstructure",
                f"behavior_packs/{BP_EMBED_FOLDER_NAME}/structures/easy_survival/compass_fortress.mcstructure",
                f"behavior_packs/{BP_EMBED_FOLDER_NAME}/structures/easy_survival/compass_bastion.mcstructure",
            ):
                if req not in names:
                    errors.append(f".mcworld missing required entry: {req}")
            if "db/LOCK" in names:
                errors.append(".mcworld must not contain db/LOCK")

            if "levelname.txt" in names:
                lname = zf.read("levelname.txt").decode("utf-8")
                if lname != world_name:
                    errors.append(f".mcworld levelname.txt mismatch: got {lname!r}, expected {world_name!r}")

            if "world_behavior_packs.json" in names:
                wbp = json.loads(zf.read("world_behavior_packs.json").decode("utf-8"))
                if not any(p.get("pack_id") == expected_uuid and p.get("version") == expected_ver for p in wbp):
                    errors.append(".mcworld world_behavior_packs.json does not match embedded pack UUID/version")

            if "level.dat" in names:
                _, _, root = parse_level_dat(zf.read("level.dat"))
                fmap = level_dat_get_map(root)
                expected_nbt = {
                    "GameType": 0,
                    "Difficulty": 1,
                    "commandsEnabled": 1,
                    "cheatsEnabled": 1,
                    "keepinventory": 1,
                    "showcoordinates": 1,
                    "pvp": 1,
                    "mobgriefing": 1,
                    "commandblockoutput": 1,
                    "sendcommandfeedback": 1,
                    "playerssleepingpercentage": 1,
                    "eduOffer": 1,
                    "LevelName": world_name.encode("utf-8"),
                }
                for key, exp in expected_nbt.items():
                    if key not in fmap:
                        errors.append(f".mcworld level.dat missing expected field: {key}")
                    elif fmap[key].value != exp:
                        errors.append(f".mcworld level.dat field '{key}': got {fmap[key].value!r}, expected {exp!r}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate & package Easy Survival World")
    parser.add_argument("--verify", action="store_true", help="Run full verification checks")
    parser.add_argument("--base-world", type=Path, default=DEFAULT_BASE_WORLD, help="Path to exported base.mcworld")
    parser.add_argument("--world-dir", type=Path, default=None, help="Path to cleanly saved local world folder (overrides --base-world)")
    parser.add_argument("--world-name", type=str, default=DEFAULT_WORLD_NAME, help="World display name")
    args = parser.parse_args()

    # Ensure pack_icon.png exists
    icon_path = BP_DIR / "pack_icon.png"
    if not icon_path.is_file():
        generate_pack_icon(icon_path)
        print(f"[INFO] Generated {icon_path.relative_to(PROJECT_ROOT)}")

    manifest, errors = validate_behavior_pack(BP_DIR)
    if errors:
        print("[FAIL] Behavior pack validation failed:")
        for e in errors:
            print(f"  - {e}")
        return 1
    fn_count = len(list((BP_DIR / "functions").rglob("*.mcfunction")))
    st_count = len(list((BP_DIR / "structures").rglob("*.mcstructure")))
    print(f"[PASS] Behavior pack static validation passed (manifest v{manifest['header']['version']}, tick.json, {fn_count} functions, loot table, {st_count} structures).")

    out_mcpack = DIST_DIR / "EasySurvivalWorld.mcpack"
    build_mcpack(BP_DIR, out_mcpack)
    print(f"[OK] Built {out_mcpack.relative_to(PROJECT_ROOT)} ({out_mcpack.stat().st_size} bytes)")

    out_mcworld: Path | None = None
    if args.world_dir is not None:
        out_mcworld = DIST_DIR / "EasySurvivalWorld.mcworld"
        build_mcworld_from_dir(args.world_dir, BP_DIR, manifest, out_mcworld, args.world_name)
        print(f"[OK] Built {out_mcworld.relative_to(PROJECT_ROOT)} from {args.world_dir} ({out_mcworld.stat().st_size} bytes)")
    elif args.base_world.is_file():
        out_mcworld = DIST_DIR / "EasySurvivalWorld.mcworld"
        build_mcworld(args.base_world, BP_DIR, manifest, out_mcworld, args.world_name)
        print(f"[OK] Built {out_mcworld.relative_to(PROJECT_ROOT)} ({out_mcworld.stat().st_size} bytes)")
    else:
        print(f"[WARN] Base world not found at {args.base_world}; skipped .mcworld build.")

    if args.verify:
        arch_errors = verify_archives(out_mcpack, out_mcworld, manifest, args.world_name)
        if arch_errors:
            print("[FAIL] Archive verification failed:")
            for e in arch_errors:
                print(f"  - {e}")
            return 1
        print("[PASS] Archive CRC32, manifest UUID sync, and level.dat integrity verification passed!")

    return 0


if __name__ == "__main__":
    sys.exit(main())
