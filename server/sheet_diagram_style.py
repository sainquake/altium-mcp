"""Style existing SchDoc objects without changing hierarchy or electrical anchors."""

from pathlib import PureWindowsPath
import re

import schematic_diagram as diagram
from symbol_primitives import FONT, BOOLS, INTS

JUSTIFICATIONS = ("bottom_left", "bottom_center", "bottom_right", "center_left", "center",
                  "center_right", "top_left", "top_center", "top_right")
BOX = {"color", "area_color", "is_solid", "line_width"}
TEXT = {"color", "x", "y", "justification", "orientation"} | FONT
COLORS = {"color", "area_color", "text_color"}
CONTACT = COLORS | FONT
LINE = {"color", "line_width"}
FIELDS = {"sheet_symbol": BOX, "rectangle": BOX, "text": TEXT,
          "sheet_name": TEXT | {"is_hidden"}, "sheet_filename": TEXT | {"is_hidden"},
          "port": CONTACT, "sheet_entry": CONTACT, "polyline": LINE, "wire": LINE,
          "net_label": TEXT - {"x", "y"}}
GROUPS = {"symbols": ("sheet_symbol", "rectangle", "text", "sheet_name", "sheet_filename"),
          "connectors": ("rectangle", "sheet_entry", "port", "text"),
          "links": ("polyline", "wire", "net_label", "text")}


def _value(key, value):
    if key in COLORS and isinstance(value, str) and re.fullmatch(r"#[a-fA-F0-9]{6}", value):
        # Altium TColor stores RGB bytes in little-endian order.
        return int.from_bytes(bytes.fromhex(value[1:]), "little")
    if key in BOOLS:
        if type(value) is not bool:
            raise ValueError(f"{key} must be a boolean")
        return int(value)
    if key == "font_name":
        name = diagram.text(value, key).strip()
        if len(name) > 128 or any(ord(c) < 32 for c in name):
            raise ValueError("font_name must be at most 128 printable characters")
        return name
    if key in ("x", "y"):
        return round(diagram.number(value, key), 4)
    if key == "justification" and isinstance(value, str):
        if value not in JUSTIFICATIONS:
            raise ValueError("unknown justification")
        return JUSTIFICATIONS.index(value)
    low, high = INTS["color" if key in COLORS else key]
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{key} must be an integer within {low}..{high}")
    return value


def _style(value, fields):
    if not isinstance(value, dict) or not value:
        raise ValueError("a style must be a nonempty object")
    diagram.fields(value, fields)
    if ("x" in value) != ("y" in value):
        raise ValueError("label x and y must be supplied together")
    return {key: _value(key, v) for key, v in value.items()}


def prepare(sheet_path, symbols, connectors, links, styles):
    spec = diagram.base(sheet_path)
    if not isinstance(styles, dict) or len(styles) > 256:
        raise ValueError("styles must map at most 256 names to style objects")
    presets = {diagram.text(k, "style name"): _style(v, set.union(*FIELDS.values()))
               for k, v in styles.items()}
    seen = set()
    spec.update(count=0, mutating=0)

    def resolve(value, kind):
        if isinstance(value, str):
            if value not in presets:
                raise ValueError(f"unknown style: {value}")
            result = presets[value]
            diagram.fields(result, FIELDS[kind])
            return result
        return _style(value, FIELDS[kind])

    def add(kind, uid, changes):
        # A port can widen on the next repaint, after native readback has finished.
        if kind == "port" and changes.keys() & FONT:
            raise ValueError("port fonts are read-only because Altium can move the far endpoint on repaint")
        uid = diagram.text(uid, "unique_id")
        if len(uid) > 128 or uid != uid.strip() or any(ord(c) < 32 for c in uid):
            raise ValueError("invalid unique_id")
        identity = (kind, uid.casefold())
        if identity in seen:
            raise ValueError(f"duplicate target: {kind} {uid}")
        if len(seen) >= 1000:
            raise ValueError("at most 1000 expanded targets are supported")
        seen.add(identity)
        prefix = str(spec["count"]) + "."
        spec[prefix + "type"] = kind
        spec[prefix + "unique_id"] = uid
        for key, value in changes.items():
            spec[prefix + "set." + key] = value
        spec["count"] += 1
        if changes:
            spec["mutating"] = 1

    def target(item, kinds, child=False):
        allowed = {"unique_id", "unique_ids", "type", "style", "overrides"}
        if not child:
            allowed |= {"sheet_name", "sheet_filename", "labels"}
        diagram.fields(item, allowed)
        kind = item.get("type", kinds[0])
        if kind not in kinds:
            raise ValueError(f"type must be one of {kinds}")
        if ("unique_id" in item) == ("unique_ids" in item):
            raise ValueError("supply exactly one of unique_id or unique_ids")
        ids = [item["unique_id"]] if "unique_id" in item else diagram.items(item["unique_ids"], "unique_ids", 1000)
        if not ids:
            raise ValueError("unique_ids must not be empty")
        changes = dict(resolve(item["style"], kind)) if "style" in item else {}
        if "overrides" in item:
            changes.update(_style(item["overrides"], FIELDS[kind]))
        for uid in ids:
            add(kind, uid, changes)
            for key in ("sheet_name", "sheet_filename"):
                if key in item:
                    if kind != "sheet_symbol":
                        raise ValueError(f"{key} requires a sheet_symbol")
                    add(key, uid, resolve(item[key], key))
        for label in diagram.items(item.get("labels", []), "labels", 1000):
            target(label, ("text",), child=True)

    for name, entries in (("symbols", symbols), ("connectors", connectors), ("links", links)):
        for entry in diagram.items(entries, name, 1000):
            target(entry, GROUPS[name])
    if not seen and styles:
        raise ValueError("named styles need explicit targets")
    return spec


def _equal(key, actual, expected):
    if key in BOOLS:
        return type(actual) is bool and actual == bool(expected)
    if key == "font_name":
        return isinstance(actual, str) and actual.casefold() == expected.casefold()
    if key in ("x", "y"):
        return type(actual) in (float, int) and abs(actual - expected) < .00001
    return type(actual) is int and actual == expected


def verify(result, spec):
    errors = []
    count = spec["count"]
    if (not isinstance(result.get("sheet_path"), str)
            or PureWindowsPath(result["sheet_path"]) != PureWindowsPath(spec["sheet_path"])):
        errors.append("target identity mismatch")
    if result.get("saved") is not False:
        errors.append("no-save guard failed")
    before, after = result.get("before"), result.get("objects")
    if (not isinstance(after, list) or not isinstance(before, list) or len(before) != count
            or (count and len(after) != count)):
        return errors + ["invalid style readback count"]
    changed = 0
    for i, row in enumerate(after):
        if (not isinstance(row, dict) or not isinstance(row.get("type"), str) or row["type"] not in FIELDS
                or not isinstance(row.get("unique_id"), str) or not isinstance(row.get("style"), dict)):
            return errors + [f"invalid object {i}"]
        kind = row["type"]
        actual = row["style"]
        if set(actual) != FIELDS[kind]:
            errors.append(f"{i}: incomplete style snapshot")
        if not count:
            continue
        p = f"{i}."
        old = before[i]
        if (not isinstance(old, dict) or not isinstance(old.get("style"), dict)
                or kind != spec[p + "type"] or row.get("unique_id") != spec[p + "unique_id"]
                or {k: v for k, v in old.items() if k != "style"} != {k: v for k, v in row.items() if k != "style"}):
            errors.append(f"{i}: target, text, geometry or ownership mismatch")
            continue
        if set(old["style"]) != FIELDS[kind]:
            errors.append(f"{i}: incomplete original style")
        different = False
        for key in FIELDS[kind]:
            field = p + "set." + key
            if field in spec:
                if not _equal(key, actual.get(key), spec[field]):
                    errors.append(f"{i}.{key}: requested style not confirmed")
                different |= not _equal(key, old["style"].get(key), spec[field])
            elif old["style"].get(key) != actual.get(key):
                errors.append(f"{i}.{key}: unrequested style change")
        changed += different
    if type(result.get("updated_count")) is not int or result["updated_count"] != changed:
        errors.append("updated count mismatch")
    if (type(result.get("was_modified")) is not bool or
            result.get("is_modified") is not (True if changed else result.get("was_modified"))):
        errors.append("unexpected Modified state")
    return errors


async def execute(bridge, exchange_dir, sheet_path, symbols, connectors, links, styles):
    spec = prepare(sheet_path, symbols, connectors, links, styles)
    return await diagram.execute(bridge, exchange_dir, "style_sheet_diagram", spec, verify_result=verify)
