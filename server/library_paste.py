"""Independent paste windows and native pad apertures, in millimetres."""

from collections import defaultdict
import math
from math import atan2, cos, pi, sin
from pathlib import PureWindowsPath

from library_geometry import EPS, hole_shape, pad_shape, rectangle
from pcb_layers import canonical_name


def polygon(shape):
    if not shape or shape.get("approximate"):
        return None
    if "polygon" in shape:
        return shape["polygon"]
    a, b = shape["segment"]
    angle = atan2(b[1]-a[1], b[0]-a[0])
    radius = shape["radius"]
    return [(x+radius*cos(start+i*pi/64), y+radius*sin(start+i*pi/64))
            for (x, y), start in ((b, angle-pi/2), (a, angle+pi/2)) for i in range(65)]


def window(item):
    if item["type"] == "region" and not item.get("holes") and len(item["points"]) >= 3:
        return item["points"]
    if item["type"] in ("fill", "track"):
        x, y, u, v = (item[k] for k in ("x1", "y1", "x2", "y2"))
        if item["type"] == "fill":
            return rectangle((x+u)/2, (y+v)/2, abs(x-u), abs(y-v), item.get("rotation", 0))["polygon"]
        return polygon(dict(segment=((x, y), (u, v)), radius=item["width"]/2))


def bounds(poly):
    xs, ys = zip(*poly)
    return min(xs), min(ys), max(xs), max(ys)


def touches(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def coverage(copper, windows):
    """Integrate vertical slices. Between vertex and intersection x values the
    slice lengths are linear, so the midpoint gives the exact polygon area.
    """
    sides = []
    cuts = set()
    for i, poly in enumerate([copper, *windows]):
        for (x, y), (u, v) in zip(poly, poly[1:]+poly[:1]):
            cuts.add(x)
            if abs(u-x) > 1e-12:
                slope = (v-y)/(u-x)
                sides.append((min(x, u), max(x, u), slope, y-x*slope, i))
    if len(sides) > 1800:
        raise ValueError("Paste geometry exceeds intersection budget")
    for j, (lo, hi, m, c, _) in enumerate(sides):
        for a, b, n, d, _ in sides[:j]:
            if abs(m-n) > 1e-14:
                x = (d-c)/(m-n)
                if max(lo, a) < x < min(hi, b):
                    cuts.add(x)
    xs = sorted(cuts)
    if len(xs)*len(sides) > 3000000:
        raise ValueError("Paste geometry exceeds integration budget")
    area = clipped = overlap = outside = 0.
    for a, b in zip(xs, xs[1:]):
        mid = (a+b)/2
        events = sorted((m*mid+c, i) for lo, hi, m, c, i in sides if lo < mid < hi)
        active = set()
        previous = 0
        for y, i in events:
            strip = (b-a)*(y-previous)
            inside = 0 in active
            count = len(active)-int(inside)
            if inside:
                area += strip
                if count:
                    clipped += strip
                if count > 1:
                    overlap += strip
            elif count:
                outside += strip
            active.symmetric_difference_update({i})
            previous = y
    if area <= EPS*EPS:
        raise ValueError("Degenerate copper or drill polygon")
    return dict(copper_mm2=area, covered_mm2=clipped, coverage_percent=100*clipped/area,
                overlap_mm2=overlap, outside_mm2=outside)


def settings(row):
    return [dict(library_path=row["library_path"], footprint_name=row["component_name"],
                 pad_name=pad["name"], pad_index=i, paste_mode=pad["settings"]["paste_mode"],
                 paste_expansion_mm=pad["settings"]["paste_expansion_mm"],
                 paste_cache_valid=pad["settings"].get("paste_cache_valid"))
            for i, pad in enumerate(row["pad_details"])]


def validate_baseline(rows):
    if not isinstance(rows, list) or any(
            not isinstance(r, dict) or any(not isinstance(r.get(k), str) for k in ("library_path", "footprint_name", "pad_name"))
            or type(r.get("pad_index")) is not int or type(r.get("paste_mode")) is not int
            or type(r.get("paste_expansion_mm")) not in (int, float)
            or not math.isfinite(r["paste_expansion_mm"]) for r in rows):
        raise ValueError("paste_baseline must be a previous paste_settings list")


def compare_settings(before, after):
    """Use physical ordinal for repeated names, ignoring unrelated iterator reorder."""
    def grouped(rows):
        result = defaultdict(list)
        for r in rows:
            key = (PureWindowsPath(r["library_path"]), r["footprint_name"].casefold(), r["pad_name"].casefold())
            result[key].append(r)
        return result
    old, new = grouped(before), grouped(after)
    differences = []
    for key in old.keys() | new.keys():
        def ordered(items):
            return sorted(items, key=lambda r: r["pad_index"])
        a, b = ordered(old[key]), ordered(new[key])
        if len(a) != len(b):
            differences.append(dict(reason="membership", before=a, after=b))
            continue
        for previous, current in zip(a, b):
            if (previous["paste_mode"] != current["paste_mode"] or
                    previous.get("paste_cache_valid") != current.get("paste_cache_valid") or
                    abs(previous["paste_expansion_mm"]-current["paste_expansion_mm"]) > EPS):
                differences.append(dict(reason="settings", before=previous, after=current))
    return differences


def aperture(pad, side, rules):
    settings = pad["settings"]
    mode = settings["paste_mode"]
    if mode == 0:
        return "disabled", None
    if mode == 2 and settings.get("paste_cache_valid", 2) != 2:
        return "unconfirmed_manual", None
    expansion = settings["paste_expansion_mm"] if mode == 2 else rules["rule_paste_expansion_mm"] if mode == 1 else None
    if expansion is None:
        return "rule_dependent" if mode == 1 else "unknown_mode", None
    shape = pad_shape(pad, side, expansion)
    if not shape and min(side["width_mm"], side["height_mm"])+2*expansion <= EPS:
        return "closed", None
    poly = polygon(shape)
    return ("manual" if mode == 2 else "resolved_rule", poly) if poly else ("unsupported", None)


def analyze(row, rules, check, flags):
    apertures, thermal, through = flags
    if not any(flags):
        return
    primitives = row.get("paste_primitives", [])
    windows = defaultdict(list)
    assigned = set()
    reports, drills, modes = [], [], []
    for index, item in enumerate(primitives):
        poly = window(item)
        if poly:
            windows[item["side"]].append((index, poly, bounds(poly)))
        else:
            check.defer("paste_primitive_unsupported", "Unsupported paste primitive or region with holes", index=index)
    check.result.update(paste_primitive_count=len(primitives), paste_windows=reports,
                        paste_over_drills=drills, paste_apertures=modes)
    for i, pad in enumerate(row["pad_details"]):
        target = dict(pad_name=pad["name"], pad_index=i)
        drilled = pad["hole_size_mm"] > EPS
        layer = canonical_name(pad["layer"])
        for side, idx in (("top", 0), ("bottom", 2)):
            if layer not in ("Multi-Layer", side.title()+" Layer"):
                continue
            candidates = windows[side]
            if through and drilled and candidates:
                hole = polygon(hole_shape(pad))
                if hole:
                    for j, poly, box in candidates:
                        if touches(box, bounds(hole)):
                            area = coverage(hole, [poly])["covered_mm2"]
                            if area > EPS**2:
                                hit = dict(**target, side=side, primitive_index=j, intersection_mm2=area)
                                drills.append(hit)
                                check.add("paste_window_over_drill", "Separate paste window intersects drilling", **hit)
            if pad["mode"] not in (0, 1) or (drilled and not pad["plated"]):
                continue
            stack = pad["stack"][idx]
            status, native = aperture(pad, stack, rules)
            if (drilled and through) or (not drilled and apertures):
                modes.append(dict(**target, side=side, status=status))
            if not thermal or not candidates:
                continue
            land = pad_shape(pad, stack)
            if land and land.get("approximate") and not any(
                    touches(bounds(land["polygon"]), bbox) for _, _, bbox in candidates):
                continue
            copper = polygon(land)
            if not copper:
                check.defer("paste_copper_unsupported", "Window clipping needs an exact copper boundary", **target)
                continue
            box = bounds(copper)
            matches = [(j, poly) for j, poly, bbox in candidates if touches(box, bbox)
                       and coverage(copper, [poly])["covered_mm2"] > EPS**2]
            if not matches:
                continue
            indices, polys = zip(*matches)
            assigned.update(indices)
            separate = coverage(copper, polys)
            combined = None
            if native or status in ("disabled", "closed"):
                combined = coverage(copper, [*polys, native] if native else polys)
            else:
                check.defer("paste_total_unresolved", "Effective paste needs a rule or supported pad aperture", **target)
            item = dict(**target, side=side, primitive_indices=list(indices), windows=separate,
                        aperture_status=status, effective=combined)
            reports.append(item)
            if separate["overlap_mm2"] > EPS**2:
                check.add("paste_window_overlap", "Paste windows overlap inside copper", **target, side=side)
            if separate["outside_mm2"] > EPS**2:
                check.add("paste_window_outside", "Paste windows extend beyond pad copper", **target, side=side)
            if native and combined["overlap_mm2"] > separate["overlap_mm2"] + EPS**2:
                check.add("paste_aperture_overlap", "Pad aperture overlaps standalone windows", **target, side=side)
    if thermal:
        unassigned = sorted({i for group in windows.values() for i, _, _ in group} - assigned)
        if unassigned:
            check.add("paste_window_unassigned", "Paste primitives have no matching supported copper pad",
                      "warning", primitive_indices=unassigned)
