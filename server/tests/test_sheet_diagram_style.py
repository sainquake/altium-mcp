"""Offline contract checks for styling existing SchDoc objects."""

import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sheet_diagram_style as style


class StyleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.sheet = str(self.root / "Structure_\u03a9.SchDoc")
        self.target = dict(type="wire", unique_id="AB", style={"color": "#112233"})
        wire = dict(type="wire", unique_id="AB", points=[[0, 0], [100, 0]],
                    style=dict(color=1, line_width=2))
        self.native = dict(success=True, saved=False, sheet_path=self.sheet, was_modified=False,
                           is_modified=True, updated_count=1, before=[wire], objects=[deepcopy(wire)])
        self.native["objects"][0]["style"]["color"] = 0x332211

    def prepare(self, **kwargs):
        return style.prepare(self.sheet, **{"symbols": [], "connectors": [], "links": [], "styles": {}, **kwargs})

    def test_grouped_styles(self):
        spec = self.prepare(
            symbols=[dict(unique_id="PS", style="box", sheet_name=dict(justification="top_center", x=1.5, y=-2),
                          sheet_filename=dict(is_hidden=True))],
            connectors=[dict(unique_id="CN", style="box", overrides=dict(is_solid=False), labels=[
                dict(unique_id="TXT", style=dict(font_name="Type \u0416", font_size=12, font_italic=True))])],
            links=[dict(unique_ids=["ARROW", "TAIL"], style=dict(line_width=3, color=255))],
            styles={"box": dict(color="#1234Fa", is_solid=True)})
        self.assertEqual((spec["count"], spec["mutating"]), (7, 1))
        self.assertEqual([spec[f"{i}.type"] for i in range(7)], [
            "sheet_symbol", "sheet_name", "sheet_filename", "rectangle", "text", "polyline", "polyline"])
        self.assertEqual(spec["0.set.color"], 0xFA3412)
        self.assertEqual(spec["0.set.is_solid"], 1)
        self.assertEqual(spec["1.unique_id"], "PS")
        self.assertEqual(spec["1.set.justification"], 7)
        self.assertEqual(spec["2.set.is_hidden"], 1)
        self.assertEqual(spec["3.set.is_solid"], 0)
        self.assertEqual(spec["4.set.font_name"], "Type \u0416")
        self.assertEqual(spec["6.set.color"], 255)

    def test_reject_ambiguous_or_unbounded_targets(self):
        for args in [
            dict(styles={"unused": {"color": 0}}), dict(symbols=[{}]),
            dict(symbols=[dict(unique_id="A", unique_ids=["B"])]),
            dict(connectors=[dict(unique_ids=[])]), dict(links=[dict(unique_id="A\nB")]),
            dict(symbols=[dict(unique_ids=["A", "a"])]),
            dict(symbols=[dict(unique_id="A", sheet_name="missing")]),
            dict(symbols=[dict(unique_id="A", sheet_name={"color": 0}),
                          dict(type="sheet_name", unique_id="A")]),
            dict(symbols=[dict(unique_id="A", type="text")],
                 links=[dict(unique_id="B", labels=[dict(unique_id="A")])]),
            dict(links=[dict(unique_id="A", sheet_filename={"color": 1})]),
            dict(links=[dict(unique_ids=list(map(str, range(1000))))], symbols=[dict(unique_id="S")]),
        ]:
            with self.subTest(case=list(args)), self.assertRaises(ValueError):
                self.prepare(**args)
        with self.assertRaises(ValueError):
            style.prepare(str(self.root / "Wrong.SchLib"), [], [], [], {})

    def test_reject_unsafe_fields_and_wrong_types(self):
        for fields in [dict(x=1), dict(y=1, x=float("inf")), dict(color="#abc"), dict(color=True),
                       dict(font_size=0), dict(font_italic=1), dict(font_name="X\nY"), dict(orientation=4),
                       dict(justification="middle"), dict(text="rename"), dict(line_width=1), {}]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.prepare(links=[dict(type="text", unique_id="A", style=fields)])
        for kind in ("wire", "net_label", "polyline"):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                self.prepare(links=[dict(type=kind, unique_id="A", style="move")], styles={"move": dict(x=1, y=2)})
        with self.assertRaisesRegex(ValueError, "port fonts"):
            self.prepare(connectors=[dict(type="port", unique_id="P", overrides=dict(font_bold=True))])
        with self.assertRaises(ValueError):
            self.prepare(connectors=[dict(type="sheet_entry", unique_id="E", style=dict(offset=2))])

    def test_inventory_selection_and_noop_leave_modified_alone(self):
        for dirty in (False, True):
            result = dict(self.native, updated_count=0, was_modified=dirty, is_modified=dirty,
                          objects=self.native["before"])
            spec = self.prepare(links=[dict(type="wire", unique_id="AB")])
            self.assertEqual(spec["mutating"], 0)
            self.assertEqual(style.verify(result, spec), [])
            self.assertEqual(style.verify(dict(result, before=[]), self.prepare()), [])
            self.assertEqual(style.verify(result, self.prepare(links=[dict(self.target, style={"color": 1})])), [])
            self.assertTrue(style.verify(dict(result, is_modified=not dirty), spec))

    def test_verification_catches_extra_changes_or_incomplete_readback(self):
        spec = self.prepare(links=[self.target])
        self.assertEqual(style.verify(self.native, spec), [])
        wire = self.native["objects"][0]
        for patch in [dict(type=[]), dict(unique_id="OTHER"), dict(points=[[0, 0], [101, 0]]),
                      dict(style={"color": 0x332211}), dict(style=dict(color=1, line_width=2)),
                      dict(style=dict(color=0x332211, line_width=1))]:
            with self.subTest(patch=patch):
                self.assertTrue(style.verify(dict(self.native, objects=[dict(wire, **patch)]), spec))
        for patch in [dict(saved=True), dict(sheet_path="Other.SchDoc"), dict(is_modified=False),
                      dict(updated_count=2), dict(before=[]), dict(objects=None)]:
            with self.subTest(patch=patch):
                self.assertTrue(style.verify(dict(self.native, **patch), spec))

    def test_bridge_transport_and_disk_guard(self):
        async def send(command, params):
            self.assertEqual(command, "style_sheet_diagram")
            raw = Path(params["spec_file"]).read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            self.assertIn("Structure_\u03a9.SchDoc", raw.decode("utf-8-sig"))
            self.assertIn("0.set.color=3351057", raw.decode("utf-8-sig"))
            Path(self.sheet).write_bytes(b"unexpected change")
            return {"result": json.dumps(self.native)}
        bridge = AsyncMock()
        bridge.execute_command.side_effect = send
        result = asyncio.run(style.execute(bridge, self.root, self.sheet, [], [], [self.target], {}))
        self.assertFalse(result["success"])
        self.assertIn("target file changed unexpectedly", result["verification"]["errors"])
        self.assertTrue(result["may_have_partial_changes"])
        self.assertFalse(list(self.root.glob("*.txt")))

    def test_bridge_refusal_vs_timeout(self):
        bridge = AsyncMock()
        def execute(target):
            return asyncio.run(style.execute(bridge, self.root, self.sheet, [], [], [target], {}))
        with self.assertRaises(ValueError):
            execute(dict(self.target, style=dict(x=1, y=2)))
        bridge.execute_command.assert_not_called()
        bridge.execute_command.return_value = {"command_started": False, "error": "busy"}
        self.assertFalse(execute(self.target)["may_have_partial_changes"])
        self.assertFalse(list(self.root.glob("*.txt")))
        bridge.execute_command.side_effect = TimeoutError("timeout")
        for target in [self.target, dict(type="wire", unique_id="AB")]:
            result = execute(target)
            self.assertTrue(result["outcome_unknown"])
            self.assertEqual(result["may_have_partial_changes"], "style" in target)
            self.assertTrue(Path(result["spec_file"]).exists())


if __name__ == "__main__":
    unittest.main()
