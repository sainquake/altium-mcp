"""Exact-buffer PCB mechanical preflight, write planning and readback."""

import json
from dataclasses import replace
import math
from pathlib import PureWindowsPath
import re

import board_geometry as geo
from board_geometry import Edge, EPS, UNIT, number
from document_management import absolute_path
import native_batch
from pcb_layers import canonical_name
from schematic_document import disk_state


def layer_number(value):
    name = canonical_name(f"Mechanical {value}" if type(value) is int else value, legacy_only=True)
    if not re.fullmatch(r"Mechanical [0-9]+", name):
        raise ValueError("A mechanical layer is required")
    return int(name.split()[1])


def units(value):
    return round(value/UNIT)


def mm(pair):
    return tuple(v*UNIT for v in pair)


def decode(state):
    edges, shape = [], []
    for row in state["edges"]:
        if len(row) == 5:
            edges.append(Edge(mm(row[:2]), mm(row[2:4]), row[4]*UNIT))
        else:
            edges.append(geo.arc(mm(row[:2]), row[2]*UNIT, row[3], 360 if row[3] == row[4] == 0 else row[4], row[5]*UNIT))
    vertices = state["shape"]
    for row, nxt in zip(vertices, vertices[1:]+vertices[:1]):
        start, end = mm(row[1:3]), mm(nxt[1:3])
        if row[0] == 0:
            shape.append(Edge(start, end))
        elif row[0] == 1:
            edge = geo.arc(mm(row[3:5]), row[5]*UNIT, row[6], row[7])
            if math.dist(edge.start, end) < math.dist(edge.start, start):
                edge = edge.reverse()
            shape.append(replace(edge, start=start, end=end))
        else:
            raise ValueError("Unsupported board shape segment")
    regions = [[mm(p) for p in points] for points in state["regions"]]
    return edges, shape, regions


def xy(p):
    return dict(x=units(p[0]), y=units(p[1]))


def fields(e, shape=False):
    data = xy(e.start)
    if not shape:
        data["w"] = units(e.width)
    if e.center:
        if shape:
            data.update(cx=units(e.center[0]), cy=units(e.center[1]))
        else:
            data.update(xy(e.center))
        end = e.angle+e.sweep
        data.update(r=units(e.radius), a=e.angle, b=end-360 if end > 360 else end)
    elif not shape:
        data.update(x2=units(e.end[0]), y2=units(e.end[1]))
    return data


def prepare(action, opts):
    for k in ("enable_layer", "define_board_shape", "use_centerline", "rebuild_board_regions",
              "check_board_regions", "plated", "locked"):
        if k in opts and type(opts[k]) is not bool:
            raise ValueError(k+" must be a boolean")
    if action == "draw":
        return geo.geometry(opts["tracks"], opts["arcs"], opts["circles"], opts["width_mm"])
    if action == "create":
        return geo.rectangle(opts["width_mm"], opts["height_mm"], opts["corner_radius_mm"],
                             opts["line_width_mm"], opts["origin"])
    if action == "define":
        if not opts["use_centerline"]:
            raise ValueError("Only exact centerline construction is supported")
    elif action == "verify":
        number(opts["tolerance_mm"], "tolerance_mm", True)
    elif action == "holes":
        drill = number(opts["drill_mm"], "drill_mm", True)
        pad = number(opts["pad_mm"], "pad_mm", True)
        if pad < drill or (opts["plated"] and units(pad) <= units(drill)):
            raise ValueError("Pad must cover drill with positive annular ring for plated holes")
        if number(opts["solder_mask_expansion_mm"], "mask") < 0 or number(opts["clearance_mm"], "clearance") < 0:
            raise ValueError("Mask expansion and clearance must be nonnegative")
        if not isinstance(opts["net"], str) or not re.fullmatch(r"[^\x00-\x1f]{0,255}", opts["net"]):
            raise ValueError("Invalid net")
        if not opts["plated"] and opts["net"]:
            raise ValueError("NPTH must be isolated")
        if not isinstance(opts["designator_prefix"], str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,30}", opts["designator_prefix"]):
            raise ValueError("Invalid designator_prefix")
        positions = opts["positions"]
        if not isinstance(positions, list) or not 1 <= len(positions) <= 500:
            raise ValueError("Supply 1..500 mounting hole positions")
        points = [geo.point(p) for p in positions]
        if any(math.dist(p, q) <= pad+opts["clearance_mm"] for i, p in enumerate(points) for q in points[:i]):
            raise ValueError("Mounting holes conflict within batch")
        return points
    else:
        raise ValueError("Unknown board operation")
    return []


def hole_plan(state, shape, positions, opt):
    geo.loop(shape)
    net = opt["net"]
    matches = [name for name in state["nets"] if name.casefold() == net.casefold()]
    if net and len(matches) != 1:
        raise ValueError("Net must exist exactly once on target board")
    pad, drill = opt["pad_mm"], opt["drill_mm"]
    radius = pad/2 + opt["clearance_mm"]
    mask = units(opt["solder_mask_expansion_mm"])
    items, names = [], []
    for i, p in enumerate(positions):
        name = opt["designator_prefix"]+str(i+1)
        if not geo.inside(p, shape) or min(e.gap(p) for e in shape) + EPS < radius:
            raise ValueError(f"{name} violates board edge clearance")
        found = False
        for row in state["pads"]:
            center = mm(row[1:3])
            if not row[13] and name.casefold() == row[0].casefold():
                if (found or math.dist(center, p) > EPS or not all(abs(v*UNIT-pad) < EPS for v in row[3:5])
                        or abs(row[5]*UNIT-drill) > EPS or row[6] != opt["plated"] or abs(row[7]-mask) > 1
                        or row[8] != opt["locked"] or row[9].casefold() != net.casefold()
                        or row[10:13] != [1, 1, 1] or row[14:] != [0, 0]):
                    raise ValueError(f"Different or ambiguous free pad already named {name}")
                found = True
            else:
                size = row[3]*UNIT if row[11] and row[3] == row[4] else math.hypot(*row[3:5])*UNIT
                if math.dist(center, p) <= radius + max(size, row[5]*UNIT)/2:
                    raise ValueError(f"{name} conflicts with pad {row[0]}")
        for box in state["obstacles"]:
            a, b = mm(box[:2]), mm(box[2:])
            if math.hypot(*(max(lo-v, 0, v-hi) for lo, hi, v in zip(a, b, p))) <= radius:
                raise ValueError(f"{name} intersects another PCB object's bounds")
        if not found:
            items.append(dict(name=name, w=units(pad), **xy(p)))
        names.append(name)
    return items, names, dict(net=net, plated=int(opt["plated"]), drill=units(drill), mask=mask, locked=int(opt["locked"]))


def plan(action, state, wanted, opts):
    edges, shape, regions = decode(state)
    items, outline, extras = [], [], {}
    enable = rebuild = False
    report = {}
    if action == "verify":
        report = geo.verify(edges, shape, regions, opts["tolerance_mm"], opts["check_board_regions"])
    elif action == "holes":
        items, names, extras = hole_plan(state, shape, wanted, opts)
        report = dict(designators=names, already_present=len(names)-len(items))
    else:
        enable = not state["enabled"]
        if enable and (action == "define" or not opts.get("enable_layer", True)):
            raise ValueError("Mechanical layer is disabled")
        pending = []
        for e in wanted:
            matches = [f for f in edges if e.difference(f) <= EPS]
            if len(matches) > 1 or matches and abs(matches[0].width-e.width) > EPS:
                raise ValueError("Conflicting existing mechanical geometry")
            if not matches:
                pending.append(e)
        items = [fields(e) for e in pending]
        report = dict(already_present=len(wanted)-len(items))
        if action == "define" or opts.get("define_board_shape"):
            if state["rigid_flex"] or state["substacks"] != 1 or len(regions) > 1:
                raise ValueError("Refusing rigid-flex, split regions or multiple substacks")
            if action == "create" and len(edges)+len(pending) != len(wanted):
                raise ValueError("Unrelated geometry on outline layer")
            ordered = geo.loop(edges+pending)
            if len(ordered) < 3:
                raise ValueError("At least three outline segments are required")
            verify_regions = opts.get("rebuild_board_regions", True)
            comparison = geo.verify(ordered, shape, regions, .001, verify_regions)
            if any(m["source"] == "board_shape" for m in comparison["mismatches"]):
                outline = [fields(e, True) for e in ordered]
            rebuild = verify_regions and (bool(outline) or not comparison["valid"])
            report["outline"] = comparison
    spec = dict(count=len(items), shape_count=len(outline), enable=int(enable), rebuild=int(rebuild), **extras)
    for prefix, rows in (("item", items), ("shape", outline)):
        for i, row in enumerate(rows):
            spec.update({f"{prefix}.{i}.{key}": value for key, value in row.items()})
            if len(row) > 1:
                for key in ("x", "y", "cx", "cy", "x2", "y2"):
                    if key in row and abs(row[key]+state["origin"][int("y" in key)]) > 2147483647:
                        raise ValueError("Coordinate exceeds Altium range")
    summary = dict(add_count=len(items), shape_segments=len(outline), enable_layer=enable, rebuild_board_regions=rebuild)
    return spec, summary, report


async def execute(bridge, directory, board_path, action, layer=2, dry_run=False, **opts):
    result = dict(success=False, saved=False, dry_run=dry_run, may_have_partial_changes=False, completed=[])
    try:
        if type(dry_run) is not bool:
            raise ValueError("dry_run must be a boolean")
        target = str(absolute_path(board_path, {".pcbdoc"}))
        base = dict(board_path=target, layer=layer_number(layer), holes=int(action == "holes"))
        result.update(board_path=target, mechanical_layer=f"Mechanical {base['layer']}")
        wanted = prepare(action, opts)
        disk = disk_state(target)
        command = "inspect_board_mechanics"
        request = base
        for writing in (False, True):
            raw = await native_batch.run(bridge, directory, command, request, mutating=writing)
            token = raw.pop("state", "")
            result.update(raw)
            result["success"] = False
            if token:
                state = json.loads(token)
                result["actual"] = dict(segments=len(state["shape"]), mechanical_primitives=len(state["edges"]),
                                        regions=len(state["regions"]), origin_mm=mm(state["origin"]))
                if action == "holes":
                    result["actual"]["free_pads"] = [dict(name=p[0], position_mm=mm(p[1:3]), pad_mm=p[3]*UNIT,
                        drill_mm=p[5]*UNIT, plated=bool(p[6]), mask_mm=p[7]*UNIT, locked=bool(p[8]), net=p[9],
                        mask_manual=bool(p[12])) for p in state["pads"] if not p[13]]
            if not raw["success"]:
                return json.dumps(result)
            result["may_have_partial_changes"] = writing
            if (not token or PureWindowsPath(raw["board_path"]) != PureWindowsPath(target)
                    or raw.get("saved") is not False or disk_state(target) != disk
                    or raw.get("is_modified") is not (True if writing else raw["was_modified"])):
                raise ValueError("Board identity, Modified flag or disk guard failed")
            spec, pending, report = plan(action, state, wanted, opts)
            if writing:
                if any(pending.values()) or state["origin"] != origin:
                    raise ValueError("Board readback did not confirm the requested operations")
                result["was_modified"] = initial_modified
                result["changed"] = True
                if "outline" in report:
                    result["outline"] = report["outline"]
                break
            result.update(planned=pending, changed=False, **report)
            if dry_run or not any(pending.values()):
                break
            origin, initial_modified = state["origin"], raw["was_modified"]
            request = dict(base, apply=1, expected=token, **spec)
            command = "board_mechanics"
        result.update(success=True, may_have_partial_changes=False)
    except (ValueError, KeyError, TypeError, IndexError, OSError, ArithmeticError) as exc:
        result.update(success=False, error=str(exc))
    return json.dumps(result, ensure_ascii=False)
