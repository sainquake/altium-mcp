# Project documents and PCB mechanics

All paths are absolute Windows paths. Project operations require an open local
project. Board operations require the exact open PcbDoc, including a named new
board. They reuse its buffer, restore the previous editor and project, and
never save the PCB. The SQ-T1S-ETH examples use millimetres relative to the
board origin and counterclockwise angles in degrees.

## Project membership

```python
project = r"C:\design\Card.PrjPcb"
members = [r"C:\design\BOM.BomDoc", r"C:\design\DRW.PCBDwf", r"C:\design\Output.OutJob"]
add_project_documents(project, members, dry_run=True)
add_project_documents(project, members)  # In memory
save_project(project, dry_run=True)
save_project(project)  # Only when authorized
```

- `add_document_to_project` and `add_project_documents` accept SchDoc, PcbDoc,
  SchLib, PcbLib, BomDoc, PCBDwf and OutJob. LibPkg allows libraries only.
  The single-file method still permits a named unsaved source. A batch requires
  1 to 500 existing files. Canonical full paths distinguish same-name files
  in different projects. Repeated paths are deduplicated.
- A batch checks all paths before adding any member and reports `planned`,
  `added`, `already_present`, `rejected`, `before` and live `source_paths`.
  `save_project=True` requests a separate project-only save after readback and
  requires clean physical documents. No files are copied or generated.
- `save_project(project_path, dry_run=False, ignore_virtual_bom=True)` preserves
  the original positional dry-run argument. The virtual document is identified
  by native kind or, when kind is unavailable, the exact filename
  `ActiveBOM.VirtualBOM`. The response lists `skipped_documents` and reasons.
  Physical BomDoc files always undergo existence and clean-buffer checks.
  Set `ignore_virtual_bom=False` for strict file checks on every entry.
- `project_saved` describes the project. `saved` stays false for source files.
  Saving rechecks membership against the preflight, checks for duplicate or
  missing disk entries and compares source-file hashes, timestamps and editor
  states. A save failure can leave completed additions in memory.

## Outline and mounting example

```python
pcb = r"C:\design\PCB.PcbDoc"
create_board_outline(pcb, 85.60, 53.98, corner_radius_mm=3.18, dry_run=True)
create_board_outline(pcb, 85.60, 53.98, corner_radius_mm=3.18)
verify_board_outline(pcb, mechanical_layer="Mechanical 2", tolerance_mm=0.001)
place_mounting_holes(
    pcb, [[4, 49.98], [81.6, 49.98], [81.6, 4], [4, 4]],
    drill_mm=2.2, pad_mm=5.2, plated=True, locked=True,
    solder_mask_expansion_mm=0.05, designator_prefix="MH", net=""
)
```

`create_board_outline` places four centerline tracks and, for a positive radius,
four true arcs. The radius must be strictly below half the smaller dimension.
`origin="bottom_left"` places the lower left at the current origin.
`"center"` centers the rectangle there. An explicit `[x,y]` gives a lower-left
offset. No option moves the origin or existing objects. The default layer is
Mechanical 2, the default stroke is 0.3 mm. Use `define_board_shape=False`
to create graphics only. Unrelated graphics on the same perimeter layer
prevent a combined rebuild.

`place_mounting_holes` assigns names in input order starting at 1. Free round
Multi-Layer pads use a manual mask expansion. PTH pads require a positive
annular ring. NPTH permits an isolated land at least as large as the drill
and requires an empty net. A nonempty PTH net must already exist. The tool
checks pad edges against the outline, other pads, batch members and conservative
bounds of other board objects. `clearance_mm` adds a minimum gap, default 0.
A conflicting name or position rejects the batch. Review board DRC separately.

## Working with existing geometry

```python
place_mechanical_geometry(
    pcb, layer=3, width_mm=0.2,
    tracks=[{"start": [1, 1], "end": [5, 1]}],
    arcs=[{"center": [5, 3], "radius_mm": 2, "start_angle": 270, "end_angle": 360}],
    circles=[{"center": [12, 8], "radius_mm": 1.1, "width_mm": 0.1}]
)
define_board_shape_from_layer(pcb, layer="Mechanical 2", dry_run=True)
```

Layers accept numbers and canonical aliases for Mechanical 1 through 16.
`enable_layer=True` enables just the requested layer if needed. Graphics
are free Track and Arc objects. A circle is a full arc. Input is limited
to 1000 primitives. Matching strokes are reused, conflicting widths refused.

`define_board_shape_from_layer` accepts a single simple closed centerline
loop. It resolves segment order and direction, checks joins and intersections,
retains arc centers and radii, and writes the closing vertex. A single circle
becomes four arcs. Other contours need at least three segments. Gaps, duplicate
edges, branches, multiple loops, rigid-flex and multi-stack or split boards
are rejected. Only `use_centerline=True` is supported. The default
`rebuild_board_regions=True` synchronizes the stack after setting Board Shape.
Disabling it leaves stack verification to a separate call.

`verify_board_outline` reports `valid` separately from execution `success`.
It compares exact segment data independent of start vertex and traversal,
reports bounds, counts, deviations and mismatch reasons, and samples the
stack polygon in both directions. Bounds use the requested tolerance.
Curved portions allow the additional sag of the AD24 tangent approximation
at 7.5 degree steps. `region_tessellation_deviation_mm` reports the raw
sample error. `max_deviation_mm` uses the excess beyond that allowance.
Use `check_board_regions=False` to check only graphics against Board Shape.

## Failure handling

All writers support `dry_run=True`. The PCB planner reads the live buffer,
then checks the snapshot again before mutation. It skips unchanged work and
groups actual changes inside one PCB PreProcess/PostProcess pair. Inspect
`planned`, `completed`, `actual` and `may_have_partial_changes` on failure.
A native failure can leave edits in memory. An `outcome_unknown` reply retains
the unique spec file. Check the executor and the buffer before retrying.

## Regression checks

Run offline tests with `python -m unittest server.tests.test_handoff`.
The saved-file regression below reads AD24 compound streams without launching
Altium. It checks project membership, outline closure and arc parameters,
Mechanical 2 line widths, stack bounds and four specified mounting pads.
It is specific to these three boards.

```powershell
python dev/check_cards.py C:\design\SQ-T1S-ETH
python dev/test_handoff_live.py --exercise project --source C:\design\SQ-T1S-ETH\SQ-T1S-ETH-H7
```

The opt-in live harness uses disposable files under `.altium-mcp/handoff_*/`.
Only these temporary files may be saved. Each run compares the open editor
states before and after the test. The 2026-12-25 AD24.4.1 checks covered:

| Case | Live result |
| --- | --- |
| `project` | Reproduced the virtual BOM refusal in strict mode. Saved the test project with the default filter. Rejected a missing batch member, added three files, checked disk paths and repeated without duplicates. |
| `board` | Created the rounded perimeter on a disabled layer. Verified four PTH pads, an NPTH, conflict refusal and a separate circle. Verified the perimeter and PTH settings again after saving and reopening the scratch PCB. |
| `define` | Used reversed tracks and shuffled arcs at 0.42 mm stroke with an offset origin for the rectangle. Detected the initial mismatch and verified the rebuilt shape and stack. |
| `verify` | Verified copies of H7, G and SWITCH and confirmed no rebuild was needed. The independent saved-file checks also passed. |
| `library` | Compared 102 pads across two reads of a reopened PcbLib copy. See [paste coverage](LIBRARY_VALIDATION.md). |
| `persistence` | Set manual paste expansion on two through-hole pads, saved the disposable library and reopened it. The comparison detected both expansion resets and two other cache changes. |

The automated tests also exercise mixed-case duplicate paths, LibPkg restrictions,
invalid topology, incorrect radius at equal bounds, a missing arc, a stack
expanded by 0.15 mm per edge, collisions and partial or uncertain outcomes.
Live tests did not exercise a rigid-flex board or a board-rule solver.
