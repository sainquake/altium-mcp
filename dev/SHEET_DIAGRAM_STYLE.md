# Styling a schematic diagram

`style_sheet_diagram(sheet_path, symbols, connectors, links, styles)` edits
existing objects in one exact SchDoc. It reuses the open buffer, including
unsaved edits, or opens a saved document. It never saves or compiles.
For creation, see [Sheet hierarchy and block diagrams](SCHEMATIC_DIAGRAM.md).

## Find targets

Call with only an absolute `sheet_path` to inventory supported objects. For a
smaller reply, pass targets with only their type and UID. Use the exact
`unique_id` from `objects` or from the creation tool. Text and location are
unreliable selectors because several graphics may carry the same caption.

Each target takes `unique_id` or a nonempty `unique_ids` list for objects of one
type. The first type in each row is the default.

| Argument | Supported types |
| --- | --- |
| `symbols` | `sheet_symbol`, `rectangle`, `text`, `sheet_name`, `sheet_filename` |
| `connectors` | `rectangle`, `sheet_entry`, `port`, `text` |
| `links` | `polyline`, `wire`, `net_label`, `text` |

- A sheet symbol can include `sheet_name` and `sheet_filename` styles for its
  two native captions. To select a caption directly, use its type and the
  **parent symbol UID**. The returned `caption_uid` is informational.
- A Sheet Entry has its own UID. Its row includes `owner_unique_id`, side and
  offset.
- A drawn connector or arrow can comprise several independent objects. List
  every line segment and arrowhead UID. Use `labels` for separate `text`
  targets. This list applies once per group. No spatial matching is performed.
- `style` accepts an inline object or a name defined in `styles`. Optional
  `overrides` take precedence for that target. Unspecified fields are preserved.
  A target without changes is read and checked alongside the edits.

## Example

Replace the example path and UIDs with values from the target document.

```json
{
  "sheet_path": "C:\\design\\Structure.SchDoc",
  "styles": {
    "box": {"color": "#17375E", "area_color": "#DEEAF6", "is_solid": true, "line_width": 2},
    "caption": {"font_name": "Arial", "font_size": 12, "font_bold": true, "color": "#17375E"},
    "route": {"color": "#C15220", "line_width": 1}
  },
  "symbols": [{
    "unique_id": "SYMBOL01",
    "style": "box",
    "sheet_name": "caption",
    "sheet_filename": {"is_hidden": false, "x": 1600, "y": 1200, "justification": "top_center"}
  }],
  "connectors": [{
    "unique_id": "RECT0001",
    "style": "box",
    "overrides": {"area_color": "#FAEACB"},
    "labels": [{
      "unique_id": "TEXT0001",
      "style": "caption",
      "overrides": {"x": 4000, "y": 1800, "justification": "center"}
    }]
  }, {
    "type": "sheet_entry",
    "unique_id": "ENTRY001",
    "style": {"text_color": "#124A66", "font_size": 10}
  }],
  "links": [{
    "unique_ids": ["LINE0001", "HEAD0001", "HEAD0002"],
    "style": "route"
  }]
}
```

## Writable fields

| Object | Fields |
| --- | --- |
| Sheet symbol, rectangle | `color`, `area_color`, `is_solid`, `line_width` |
| Polyline, wire | `color`, `line_width` |
| Free text | `color`, font, `justification`, `orientation`, paired `x` and `y` |
| Sheet name, sheet filename | Free text fields plus `is_hidden` |
| Net label | `color`, font, `justification`, `orientation` |
| Sheet Entry | `color`, `area_color`, `text_color`, font |
| Port | `color`, `area_color`, `text_color` |

- Colors accept `#RRGGBB` or native integers from 0 to 16777215. Readback uses
  native TColor integers, so `#112233` returns `0x332211` in decimal.
- Font fields are `font_name`, `font_size` (integer 1 to 144), `font_bold`,
  `font_italic`, `font_underline` and `font_strikeout`. Flags are booleans.
  **Port fonts are read-only.** Altium can widen a port on repaint after a
  font change and move its far electrical endpoint.
- `line_width` and `orientation` use native enum values 0 to 3.
  `justification` accepts 0 to 8 or the corresponding name in order
  `bottom_left`, `bottom_center`, `bottom_right`, `center_left`, `center`,
  `center_right`, `top_left`, `top_center`, `top_right`.
- Text positions are absolute anchors in mils, positive y upward. Electrical
  anchors, block geometry, text content, hierarchy and routing are read-only.

## Execution and verification

The tool accepts up to 256 named styles and 1000 expanded targets per call.
It validates fields, then resolves every type and UID before opening an edit
group. Missing, ambiguous or duplicate targets reject the batch. A repeated
style leaves the Modified flag alone and returns `updated_count: 0`.

Check `success`, `verification.passed`, `before`, `objects`, `updated_count`,
`was_modified`, `is_modified` and `saved`. Verification compares requested
fields, untouched style fields, object identity, exposed geometry, text,
ownership and the disk file. A native failure during editing may leave
partial changes. Inspect `failed_index` and `may_have_partial_changes`.
For `outcome_unknown`, inspect the buffer and the retained request before retrying.

## Live check

```powershell
python dev/test_sheet_diagram_style_live.py --exercise --sheet C:\design\00-Structure.SchDoc
```

The harness expects a clean structure sheet in the open project with a sheet
symbol, a rectangle wider than 500 mils, three polylines and a `5V0_SYS` label.
It edits a disposable copy, checks the results through independent schematic
and hierarchy readers, discards the copy and compares open document states,
file hashes and timestamps. Reports stay under `.altium-mcp/style_sheet_diagram_*/`.

On 2026-12-18 the Altium Designer 24 run on a copy of `00-Structure.SchDoc`
passed all 23 steps. It read 358 rows including native captions, updated eight
diagram objects and four electrical objects, and confirmed zero updates on
both repeat calls. A missing final UID, wrong type and port font request were
rejected. The original project and open document states were preserved.
