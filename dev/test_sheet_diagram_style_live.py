"""Opt-in live diagram styling checks on a disposable copy of a project sheet."""

import argparse
import asyncio
import json
import logging
from pathlib import Path
import shutil
import sys
import time

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "server"))
from test_footprint_editor_live import disk_state, document_states, editor_windows


async def run(source):
    import main
    logging.disable(logging.INFO)
    root = REPO / ".altium-mcp" / time.strftime("style_sheet_diagram_%Y%m%d_%H%M%S")
    root.mkdir(parents=True)
    sheet = root / "Style_\u03a9.SchDoc"
    report = dict(steps=[], saved=False, passed=False, root=str(root))
    context = original = active = None
    opened = uncertain = False
    guarded = {}

    async def call(label, tool, *args, refused=False, **kwargs):
        nonlocal uncertain
        for _ in range(40):
            windows = editor_windows()
            if windows and all(w["responding"] for w in windows):
                break
            await asyncio.sleep(.5)
        else:
            uncertain = True
            raise RuntimeError("Altium is not responding")
        result = json.loads(await tool(None, *args, **kwargs))
        (root / f"{label}.json").write_text(json.dumps(result, indent=2), encoding="ascii")
        step = dict(label=label, success=result.get("success"), updated=result.get("updated_count"),
                    error=result.get("error"))
        report["steps"].append(step)
        print(json.dumps(step), flush=True)
        if result.get("outcome_unknown") or result.get("close_outcome_unknown") or result.get("command_started") is False:
            uncertain = True
            raise RuntimeError("Executor unavailable or outcome unknown")
        if refused:
            assert result.get("success") is False and result.get("may_have_partial_changes") is False, step
        else:
            assert result.get("success", True) and "error" not in result, (step, result.get("verification"))
        assert not result.get("saved")
        return result

    async def style(label, **kwargs):
        return await call(label, main.style_sheet_diagram, str(sheet), **kwargs)

    def objects(rows):
        return {(o["type"], o["unique_id"]): o for o in rows}

    def open_states(state):
        return {d["path"]: (d["modified"], d["active"]) for d in state["documents"]}

    try:
        context = await call("context", main.list_open_documents)
        active = next(d["path"] for d in context["documents"] if d["active"])
        original = await call("project", main.get_project_info)
        assert any(Path(d["path"]) == source and d["state"] != "modified" for d in original["documents"])
        guarded = {p: disk_state(p) for p in (Path(original["project_path"]), *(Path(d["path"]) for d in original["documents"]))}
        shutil.copy2(source, sheet)
        guarded[sheet] = disk_state(sheet)
        await call("open_copy", main.open_document, str(sheet))
        opened = True
        inventory = await style("inventory")
        assert not inventory["is_modified"] and inventory["updated_count"] == 0
        rows = inventory["objects"]
        original_rows = objects(rows)
        report["inventory_count"] = len(rows)
        symbol = next(o for o in rows if o["type"] == "sheet_symbol")
        box = next(o for o in rows if o["type"] == "rectangle" and o["width"] > 500)
        label = next(o for o in rows if o["type"] == "text" and o["text"] == "5V0_SYS")
        lines = [o["unique_id"] for o in rows if o["type"] == "polyline"][:3]
        assert len(lines) == 3
        uid = symbol["unique_id"]
        old = original_rows["sheet_name", uid]["style"]
        options = dict(
            styles=dict(box=dict(color="#102030", area_color="#DDEEFF", line_width=3, is_solid=True),
                        caption=dict(font_name="Tahoma", font_size=16, font_bold=False, font_italic=True,
                                     font_underline=True, font_strikeout=False, color="#2211AA"),
                        route=dict(color="#CA3401", line_width=1)),
            symbols=[dict(unique_id=uid, style="box",
                          sheet_name=dict(x=old["x"] + 25, y=old["y"] + 50, color="#102030",
                                          justification="bottom_center", font_bold=False, font_size=15),
                          sheet_filename=dict(is_hidden=True, color="#314159", font_size=11))],
            connectors=[dict(unique_id=box["unique_id"], style="box", overrides=dict(is_solid=False),
                             labels=[dict(unique_id=label["unique_id"], style="caption",
                                          overrides=dict(x=label["style"]["x"] + 50, y=label["style"]["y"] + 20,
                                                         orientation=1, justification="center_right"))])],
            links=[dict(unique_ids=lines, style="route")])
        missing = dict(unique_id="MCP_MISSING", style="route")
        await style("reject_missing_last", refused=True, **{**options, "links": options["links"] + [missing]})
        await style("reject_wrong_kind", refused=True, links=[dict(unique_id=uid, style=dict(color=1))])
        assert original_rows == objects((await style("after_refusals"))["objects"])
        clean = await style("clean_noop", symbols=[dict(unique_id=uid, style=symbol["style"])])
        assert not clean["is_modified"] and clean["updated_count"] == 0
        changed = await style("apply", **options)
        assert changed["updated_count"] >= 5 and changed["is_modified"] and not changed["was_modified"]
        current = objects(changed["objects"])
        assert current["sheet_symbol", uid]["style"]["color"] == 0x302010
        assert current["text", label["unique_id"]]["style"]["font_name"] == "Tahoma"
        repeat = await style("repeat", **options)
        assert repeat["updated_count"] == 0 and repeat["was_modified"] and repeat["is_modified"]
        reread = objects((await style("reread"))["objects"])
        assert reread == {**original_rows, **current}, "Unexpected changes outside named targets"
        entry = dict(name="MCP_IN", side="left", offset=200, io_type="input")
        props = dict(designator="MCP_STYLE", filename="MCP_TEST.SchDoc", x=300, y=400,
                     width=900, height=800, entries=[entry])
        native = await call("add_entry", main.edit_sheet_symbols, str(sheet), [dict(op="add", properties=props)])
        entry_id = next(o for o in native["objects"] if o["designator"] == "MCP_STYLE")["entries"][0]["unique_id"]
        additions = [dict(op="add", type="wire", properties=dict(points=[2000, 100, 2400, 100])),
                     dict(op="add", type="net_label", properties=dict(x=2000, y=100, text="MCP_NET")),
                     dict(op="add", type="port", properties=dict(x=2400, y=100, name="MCP_PORT", width=700))]
        pins = await call("add_electrical", main.edit_schematic, str(sheet), additions)
        ids = {r["type"]: r["unique_id"] for r in pins["results"]}
        contact = dict(color="#123456", area_color="#FFEECC", text_color="#5500DD")
        await style("reject_port_resize", refused=True, connectors=[
            dict(type="port", unique_id=ids["port"], style=dict(font_size=12, font_bold=True))])
        native_options = dict(
            connectors=[dict(type="sheet_entry", unique_id=entry_id, style=dict(contact, font_size=12, font_bold=True)),
                        dict(type="port", unique_id=ids["port"], style=contact)],
            links=[dict(type="wire", unique_id=ids["wire"], style=dict(color="#AB7654", line_width=2)),
                   dict(type="net_label", unique_id=ids["net_label"], style=dict(color="#432112", font_italic=True))])
        applied = await style("style_electrical", **native_options)
        assert applied["updated_count"] == 4
        repeat = await style("electrical_noop", **native_options)
        assert repeat["updated_count"] == 0 and repeat["objects"] == applied["objects"]
        assert (await call("verify_electrical", main.edit_schematic, str(sheet), []))["objects"] == pins["objects"]
        assert (await call("verify_hierarchy", main.edit_sheet_symbols, str(sheet), []))["objects"] == native["objects"]
        report["passed"] = True
    finally:
        try:
            if not uncertain and opened:
                await call("discard", main.close_document, str(sheet), require_clean=False)
                opened = False
                await call("restore_active", main.open_document, active)
                await call("restore_project", main.select_project, original["project_path"])
                final = await call("final_project", main.get_project_info)
                final_context = await call("final_context", main.list_open_documents)
                report["context_restored"] = (document_states(final) == document_states(original)
                                              and open_states(context) == open_states(final_context))
        finally:
            report["unchanged_on_disk"] = all(disk_state(p) == state for p, state in guarded.items())
            report["scratch_closed"] = not opened
            report["passed"] = bool(report["passed"] and not opened and report.get("context_restored")
                                    and report["unchanged_on_disk"])
            (root / "report.json").write_text(json.dumps(report, indent=2), encoding="ascii")
            print(json.dumps({k: v for k, v in report.items() if k != "steps"}), flush=True)
    assert report["passed"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exercise", action="store_true", required=True)
    parser.add_argument("--sheet", type=Path, required=True, help="Clean project structure sheet with a 5V0_SYS label")
    asyncio.run(run(parser.parse_args().sheet.resolve()))
