"""Handoff regressions without launching Altium."""

import asyncio
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import board_geometry as geo
import board_mechanics as board
import document_management as docs
import library_paste as paste
import library_validation as validation
import project_documents as batch
import schematic_document as project


def raw_state(width=.3, radius=3.18):
    perimeter = geo.rectangle(85.6, 53.98, radius, width, "bottom_left")
    state = dict(origin=[10000, 30000], shape=[], edges=[], regions=[], enabled=True, rigid_flex=False,
                 substacks=1, obstacles=[], pads=[], nets=["GND"])
    for edge in perimeter:
        x, y = map(board.units, edge.start)
        u, v = map(board.units, edge.end)
        w = board.units(width)
        if edge.center:
            arc = [*map(board.units, edge.center), board.units(radius), edge.angle, edge.angle+90]
            state["edges"].append([*arc, w])
            state["shape"].append([1, x, y, *arc])
        else:
            state["edges"].append([x, y, u, v, w])
            state["shape"].append([0, x, y])
    state["regions"] = [[list(map(board.units, e.start)) for e in perimeter]]
    return state


class PerimeterTests(unittest.TestCase):
    def test_width_independent_and_order_independent(self):
        for width in (.1, .3, .8):
            edges, shape, _ = board.decode(raw_state(width))
            shuffled = [e.reverse() for e in edges[1::2]] + edges[::2]
            self.assertTrue(geo.verify(shuffled, shape[2:]+shape[:2], [], check_regions=False)["valid"])
            self.assertAlmostEqual(geo.bounds(geo.loop(shuffled))[2], 85.6, places=5)
            self.assertEqual(len([e for e in geo.loop(shuffled) if e.center]), 4)

    def test_same_bounds_wrong_radius_missing_arc_and_wrong_stack(self):
        expected = geo.rectangle(85.6, 53.98, 3.18, .3, "bottom_left")
        wrong = geo.rectangle(85.6, 53.98, 3.33, .3, "bottom_left")
        self.assertEqual(geo.bounds(expected), geo.bounds(wrong))
        self.assertFalse(geo.verify(expected, wrong, [], check_regions=False)["valid"])
        self.assertFalse(geo.verify(expected[:-1], expected, [], check_regions=False)["valid"])
        extended = geo.rectangle(85.9, 54.28, 3.33, .3, [-.15, -.15])
        result = geo.verify(expected, expected, [[e.start for e in extended]])
        self.assertFalse(result["valid"])
        self.assertAlmostEqual(result["mismatches"][0]["deviation_mm"], .15)

    def test_invalid_topology_and_dimensions(self):
        box = geo.rectangle(10, 5, 0, .3, "center")
        self.assertEqual(len(box), 4)
        vertices = [(0, 0), (5, 5), (0, 5), (5, 0)]
        crossing = [geo.Edge(a, b) for a, b in zip(vertices, vertices[1:]+vertices[:1])]
        for bad in [crossing, box[:-1], box+box[:1], box+geo.rectangle(2, 1, 0, .1, [12, 12])]:
            with self.assertRaises(ValueError):
                geo.loop(bad)
        for radius in (-1, 3, 5, float("nan")):
            with self.assertRaises(ValueError):
                geo.rectangle(10, 5, radius, .3, "center")

    def test_draw_and_shape_preflight(self):
        state = raw_state(radius=0)
        edges, _, _ = board.decode(state)
        for name in (2, "Mechanical 2", "eMechanical2", "mech-2"):
            self.assertEqual(board.layer_number(name), 2)
        for bad in ("Top Layer", 0, True, 17):
            with self.assertRaises(ValueError):
                board.layer_number(bad)
        for radius in (-1, 0):
            with self.assertRaises(ValueError):
                geo.geometry([], [], [dict(radius_mm=radius, center=[0, 0])], .3)
        circle = geo.geometry([], [], [dict(radius_mm=2, center=[0, 0])], .3)
        self.assertEqual(len(geo.loop(circle)), 4)
        self.assertFalse(any(board.plan("define", state, [], {})[1].values()))
        self.assertEqual(board.plan("draw", state, edges+circle, {})[1]["add_count"], 1)
        for patch in [dict(rigid_flex=True), dict(substacks=2), dict(regions=[[], []])]:
            with self.assertRaises(ValueError):
                board.plan("define", dict(state, **patch), [], {})

    def test_mount_preflight(self):
        state = raw_state()
        opt = dict(positions=[[4, 49.98], [81.6, 49.98], [81.6, 4], [4, 4]], pad_mm=5.2, drill_mm=2.2,
                   clearance_mm=0, plated=True, net="", designator_prefix="MH", locked=True, solder_mask_expansion_mm=.05)
        def plan(**changes):
            options = {**opt, **changes}
            return board.plan("holes", state, board.prepare("holes", options), options)
        self.assertEqual(plan()[0]["count"], 4)
        self.assertEqual(plan(plated=False, pad_mm=2.2)[0]["plated"], 0)
        self.assertEqual(plan(net="GND")[0]["net"], "GND")
        for patch in [dict(net="bad"), dict(net="GND", plated=False), dict(drill_mm=6),
                      dict(positions=[[5, 5], [6, 6]]), dict(positions=[[2.61, 2.61]]), dict(clearance_mm=2)]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                plan(**patch)
        state["obstacles"].append([board.units(v) for v in (4, 4, 6, 6)])
        with self.assertRaises(ValueError):
            plan()

    def test_dry_run_no_write_and_unknown_result(self):
        bridge = AsyncMock()
        target = str(Path.cwd()/"Scratch.PcbDoc")
        read = dict(success=True, saved=False, board_path=target, state=json.dumps(raw_state(radius=0)),
                    was_modified=False, is_modified=False)
        with tempfile.TemporaryDirectory() as root:
            async def draw(dry):
                return json.loads(await board.execute(bridge, root, target, "draw", dry_run=dry,
                    tracks=[], arcs=[], circles=[dict(center=[2, 3], radius_mm=1)], width_mm=.2))
            bridge.execute_command.return_value = {"result": read}
            self.assertTrue(asyncio.run(draw(True))["success"])
            self.assertEqual(bridge.execute_command.await_count, 1)
            bridge.execute_command.side_effect = [{"result": read}, TimeoutError()]
            result = asyncio.run(draw(False))
            self.assertTrue(result["outcome_unknown"] and result["may_have_partial_changes"])
            self.assertTrue(Path(result["spec_file"]).is_file())


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = str(self.root / "Test.PrjPcb")
        Path(self.project).write_text("[Design]\nVersion=1.0\n")
        self.paths = [str(self.root / name) for name in ("BOM.BomDoc", "DRW.PCBDwf", "Output.OutJob")]
        for path in self.paths:
            Path(path).touch()

    def test_virtual_only_save_and_strict_switch(self):
        bridge = AsyncMock()
        skip = [dict(path="ActiveBOM.VirtualBOM", reason="VirtualBOM")]
        def reply(dry):
            return dict(success=True, result=dict(success=True, saved=False, project_saved=not dry, source_paths=[],
                                    skipped_documents=skip, source_states_unchanged=True, project_path=self.project))
        bridge.execute_command.side_effect = [reply(True), reply(False)]
        def run(strict):
            spec = project.prepare_project(self.project, False, not strict)
            return json.loads(asyncio.run(project.execute(bridge, self.root, "save_project", spec)))
        saved = run(False)
        self.assertTrue(saved["project_saved"], saved)
        bridge.execute_command.side_effect = [reply(True)]
        self.assertFalse(run(True)["success"])
        skip[0]["path"] = self.paths[0]
        bridge.execute_command.side_effect = [reply(True)]
        self.assertFalse(run(False)["success"])

    def test_all_or_nothing_and_duplicate_paths(self):
        for path in self.paths:
            docs.prepare("add_document_to_project", path, project_path=self.project)
            with self.assertRaises(ValueError):
                docs.prepare("create_document", path)
        bridge = AsyncMock()
        result = asyncio.run(batch.execute(bridge, self.root, self.project, self.paths+[str(self.root/"X.OutJob")]))
        self.assertEqual(len(result["rejected"]), 1)
        bridge.execute_command.assert_not_called()
        lib = self.root/"Test.LibPkg"
        lib.touch()
        self.assertEqual(len(batch.prepare(str(lib), self.paths, False, False)[2]), 3)
        second = self.root/"Other"/"BOM.BomDoc"
        second.parent.mkdir()
        second.touch()
        paths = batch.prepare(self.project, self.paths+[self.paths[0].upper(), str(second)], False, False)[1]
        self.assertEqual(len(paths), 4)

    def test_wrong_project_and_duplicate_disk_membership(self):
        bridge = AsyncMock()
        bridge.execute_command.return_value = dict(result=dict(success=True, saved=False,
            project_path=str(self.root/"Other.PrjPcb"), before=[], source_paths=self.paths, added=self.paths))
        result = asyncio.run(batch.execute(bridge, self.root, self.project, self.paths))
        self.assertFalse(result["success"])
        self.assertTrue(result["may_have_partial_changes"])
        Path(self.project).write_text("[Document1]\nDocumentPath=BOM.BomDoc\n[Document2]\nDocumentPath=bom.bomdoc\n")
        with self.assertRaises(ValueError):
            project.project_documents(self.project)


class PasteTests(unittest.TestCase):
    def setUp(self):
        self.pad = dict(name="EP", layer="Top Layer", mode=0, x_mm=0, y_mm=0, rotation=0, plated=False,
                        settings=dict(paste_mode=2, paste_expansion_mm=-3), hole_size_mm=0, hole_type=0,
                        hole_rotation=0, stack=[dict(shape="rectangle", width_mm=4, height_mm=4)]*3)
        self.row = dict(library_path="C:/Test.PcbLib", component_name="QFN", library_kind="PCBLIB",
                        pad_details=[self.pad], paste_primitives=[
                            dict(type="fill", side="top", x1=-2, y1=-2, x2=0, y2=2),
                            dict(type="fill", side="top", x1=-1, y1=-1, x2=3, y2=1)])

    def test_clipped_union_and_drill(self):
        self.row["pad_details"].append(dict(self.pad, name="N", layer="Multi-Layer", hole_size_mm=1))
        check = validation.Check(self.row, 50)
        paste.analyze(self.row, validation.DEFAULTS, check, (True, True, True))
        area = check.result["paste_windows"][0]["windows"]
        self.assertEqual((area["covered_mm2"], area["coverage_percent"]), (12, 75))
        self.assertEqual((area["overlap_mm2"], area["outside_mm2"]), (2, 2))
        self.assertTrue({"paste_window_overlap", "paste_window_outside", "paste_window_over_drill"}
                        <= {i["code"] for i in check.issues})

    def test_zero_expansion_is_an_aperture_and_unknown_rule_is_deferred(self):
        self.pad["settings"]["paste_expansion_mm"] = 0
        check = validation.Check(self.row, 50)
        paste.analyze(self.row, validation.DEFAULTS, check, (True, True, True))
        self.assertEqual(check.result["paste_windows"][0]["effective"]["coverage_percent"], 100)
        self.assertIn("paste_aperture_overlap", [i["code"] for i in check.issues])
        self.pad["settings"]["paste_mode"] = 1
        check = validation.Check(self.row, 50)
        paste.analyze(self.row, validation.DEFAULTS, check, (True, True, True))
        self.assertIsNone(check.result["paste_windows"][0]["effective"])
        self.assertEqual(check.result["paste_apertures"][0]["status"], "rule_dependent")

    def test_reopened_manual_paste_reset(self):
        self.pad.update(layer="Multi-Layer", plated=True, hole_size_mm=1)
        before = paste.settings(self.row)
        paste.validate_baseline(before)
        self.assertFalse(paste.compare_settings(before, deepcopy(before)))
        self.pad["settings"]["paste_mode"] = 1
        self.assertEqual(paste.compare_settings(before, paste.settings(self.row))[0]["reason"], "settings")
        self.assertEqual(paste.compare_settings(before, [])[0]["reason"], "membership")
        with self.assertRaises(ValueError):
            paste.validate_baseline([{}])


if __name__ == "__main__":
    unittest.main()
