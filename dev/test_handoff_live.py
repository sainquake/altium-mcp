"""Opt-in MCP smoke tests. Write only to disposable copies under .altium-mcp."""

import argparse
import asyncio
import json
import logging
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))
import main
from test_footprint_editor_live import editor_windows
from schematic_document import disk_state, project_documents


async def run(source, case):
    logging.disable(logging.INFO)
    work = Path(tempfile.mkdtemp(prefix="handoff_", dir=ROOT / ".altium-mcp"))
    print(work, flush=True)
    unknown = False
    opened = []
    steps = []
    guarded = {}

    def copy(name, dest=None):
        path = source / name
        guarded[path] = disk_state(path)
        return str(shutil.copy2(path, work / (dest or name)))

    async def call(name, *args, refused=False, **kwargs):
        nonlocal unknown
        for _ in range(60):
            windows = editor_windows()
            if windows and all(w["responding"] for w in windows):
                break
            await asyncio.sleep(.5)
        else:
            unknown = True
            raise RuntimeError("Altium is not responding")
        result = json.loads(await getattr(main, name)(None, *args, **kwargs))
        steps.append(name)
        (work / f"{len(steps):02d}_{name}.json").write_text(json.dumps(result, indent=2), encoding="ascii")
        print(name, result.get("success"), str(result.get("error", ""))[:200], flush=True)
        if result.get("outcome_unknown") or result.get("close_outcome_unknown") or result.get("command_started") is False:
            unknown = True
            raise RuntimeError("Inspect executor and temporary buffers before continuing")
        assert bool(result.get("success", "error" not in result)) != refused, str(result)[:700]
        return result

    def state(result):
        return {d["path"]: (d["modified"], d["active"]) for d in result["documents"]}

    original = await call("list_open_documents")
    active = next((p for p, (_, focused) in state(original).items() if focused), None)
    project = (await call("get_project_info"))["project_path"]
    try:
        if case == "project":
            target = work / "Smoke.PrjPcb"
            copy("00-Structure.SchDoc")
            target.write_bytes(b"[Design]\r\nVersion=1.0\r\n")
            members = [copy(name) for name in ("BOM.BomDoc", "DRW.PCBDwf", "Output.OutJob")]
            await call("open_project", str(target))
            opened.append(str(target))
            await call("add_document_to_project", str(target), str(work / "00-Structure.SchDoc"))
            check = await call("save_project", str(target), dry_run=True)
            if check.get("skipped_documents"):
                await call("save_project", str(target), dry_run=True, ignore_virtual_bom=False, refused=True)
            await call("save_project", str(target))
            await call("add_project_documents", str(target), members + [str(work / "Missing.SchDoc")], refused=True)
            preview = await call("add_project_documents", str(target), members, dry_run=True)
            assert preview["planned"] == members and not preview["added"]
            changed = await call("add_project_documents", str(target), members, save_project=True)
            assert changed["added"] == members and changed["project_saved"]
            repeat = await call("add_project_documents", str(target), members)
            assert repeat["already_present"] == members and not repeat["added"]
            assert project_documents(target) == {str(p).casefold() for p in members + [str(work / "00-Structure.SchDoc")]}
        else:
            await board_checks(case, call, copy, work, opened)
    finally:
        if not unknown:
            for path in reversed(opened):
                await call("close_document", path, require_clean=False)
            if active and active.lower().endswith((".pcbdoc", ".schdoc", ".pcblib", ".schlib")):
                await call("open_document", active)
            await call("select_project", project)
            assert state(original) == state(await call("list_open_documents"))
        assert all(disk_state(p) == original_state for p, original_state in guarded.items())
    print("PASS", case, len(steps), flush=True)


async def board_checks(case, call, copy, work, opened):
    if case in ("library", "persistence"):
        path = copy("../Lib/SQ-T1S-ETH.PcbLib", "Windows.PcbLib")
        names = ["MCHP_LMX32_5x5_P0.5_EP3.5", "MCHP_Q6A64_8x8_P0.4_EP4.3", "MOLEX_70551-0036"]
        baseline = None
        for i in range(2):
            await call("open_document", path)
            opened.append(path)
            if case == "persistence" and not i:
                await call("set_footprint_pad_settings", library_path=path, footprint_name=names[-1],
                           pad_names=["1", "2"], mode="manual", paste_expansion_mm=-.15)
            read = await call("validate_library_components", path, names, paste_baseline=baseline)
            assert read["verification"]["passed"] and read["returned_count"] == 3
            assert any(r["paste_windows"] for r in read["components"])
            if case == "persistence":
                if not i:
                    manual = [r for r in read["paste_settings"] if r["footprint_name"] == names[-1]
                              and r["pad_name"] in ("1", "2")]
                    assert len(manual) == 2 and all(r["paste_mode"] == 2 for r in manual)
                    await call("save_document", path)
                else:
                    print("Reopen differences", read["paste_comparison"]["count"], flush=True)
                    for diff in read["paste_comparison"]["differences"]:
                        assert diff["before"]["footprint_name"] == names[-1] and read["valid"] is False
            elif baseline:
                assert read["paste_comparison"]["matches"]
            baseline = read["paste_settings"]
            await call("close_document", path)
            opened.clear()
        return
    if case == "verify":
        for variant in ("H7", "G", "SWITCH"):
            path = copy(f"../SQ-T1S-ETH-{variant}/PCB.PcbDoc", variant+".PcbDoc")
            await call("open_document", path)
            opened.append(path)
            read = await call("verify_board_outline", path)
            assert read["valid"], read["mismatches"][:3]
            assert not (await call("define_board_shape_from_layer", path, 2, dry_run=True))["planned"]["shape_segments"]
            await call("close_document", path)
            opened.clear()
        return
    path = str(work / "New.PcbDoc")
    await call("create_document", path)
    opened.append(path)
    if case == "define":
        from board_geometry import rectangle
        edges = rectangle(85.6, 53.98, 3.18, .42, [5, 10])
        lines = [dict(start=list(e.end), end=list(e.start)) for e in edges if not e.center]
        arcs = [dict(center=list(e.center), radius_mm=e.radius, start_angle=e.angle, end_angle=e.angle+90)
                for e in reversed(edges) if e.center]
        await call("place_mechanical_geometry", path, 2, tracks=lines, arcs=arcs, width_mm=.42)
        assert not (await call("verify_board_outline", path))["valid"]
        await call("define_board_shape_from_layer", path, "Mech2")
        assert (await call("verify_board_outline", path))["valid"]
        return
    dims = (path, 85.6, 53.98, 3.18)
    await call("create_board_outline", *dims, dry_run=True)
    await call("create_board_outline", *dims)
    assert not (await call("create_board_outline", *dims))["changed"]
    assert (await call("verify_board_outline", path))["valid"]
    holes = (path, [[4, 49.98], [81.6, 49.98], [81.6, 4], [4, 4]], 2.2, 5.2)
    await call("place_mounting_holes", *holes)
    assert not (await call("place_mounting_holes", *holes))["changed"]
    await call("place_mounting_holes", path, [[20,20]], 2, 2, plated=False, designator_prefix="NP")
    await call("place_mounting_holes", path, [[4,4]], 2, 3, designator_prefix="XX", refused=True)
    await call("place_mechanical_geometry", path, 3, circles=[dict(center=[20,20],radius_mm=3)])
    await call("save_document", path)
    await call("close_document", path)
    opened.clear()
    await call("open_document", path)
    opened.append(path)
    assert (await call("verify_board_outline", path))["valid"]
    assert not (await call("place_mounting_holes", *holes, dry_run=True))["planned"]["add_count"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--exercise", choices=["project", "verify", "board", "define", "library", "persistence"], required=True)
    args = parser.parse_args()
    asyncio.run(run(args.source.resolve(), args.exercise))
