"""Independent, read-only SQ-T1S-ETH regression for the AD24 binary fixture."""

import argparse
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import board_geometry as geo
import board_mechanics as mechanics
import pcblib_file as ole
from schematic_document import project_documents


def records(data, chunks=1):
    i = 0
    while i < len(data):
        i += 1
        fields = []
        for _ in range(chunks):
            n, = struct.unpack_from("<I", data, i)
            i += 4
            if i+n > len(data):
                raise ValueError("Truncated record")
            fields.append(data[i:i+n])
            i += n
        yield fields


def check(path):
    root, temporary = ole._open_root(path)
    try:
        def data(name):
            store = root.OpenStorage(name, None, ole._CHILD, None, 0)
            return ole._read_stream(store, "Data")
        board = ole._fields(data("Board6")[4:])
        def coord(key):
            return round(float(board[key].split("mil")[0])*10000)
        if board["LAYER58MECHENABLED"] != "TRUE":
            raise ValueError("Mechanical 2 disabled")
        ox, oy = coord("ORIGINX"), coord("ORIGINY")
        shape, graphics = [], []
        for i in range(9):
            vertex = [int(board[f"KIND{i}"]), coord(f"VX{i}")-ox, coord(f"VY{i}")-oy]
            if vertex[0]:
                vertex.extend([coord(f"CX{i}")-ox, coord(f"CY{i}")-oy, coord(f"R{i}"),
                               float(board[f"SA{i}"]), float(board[f"EA{i}"])])
            shape.append(vertex)
        if shape[0][:3] != shape.pop()[:3] or "VX9" in board:
            raise ValueError("Bad closing vertex")
        for (row,) in records(data("Tracks6")):
            if row[0] == 58:
                x, y, u, v, w = struct.unpack_from("<5i", row, 13)
                graphics.append([x-ox, y-oy, u-ox, v-oy, w])
        for (row,) in records(data("Arcs6")):
            if row[0] == 58:
                x, y, r, a, b, w = struct.unpack_from("<iiiddi", row, 13)
                graphics.append([x-ox, y-oy, r, a, b, w])
        region = data("BoardRegions")
        pos = 27 + struct.unpack_from("<I", region, 23)[0]
        n, = struct.unpack_from("<I", region, pos)
        points = [(x-ox, y-oy) for x, y in struct.iter_unpack("<dd", region[pos+4:pos+4+16*n])]
        if len(points) != n:
            raise ValueError("Truncated BoardRegions stream")
        edges, outline, regions = mechanics.decode(dict(shape=shape, edges=graphics, regions=[points]))
        expected = geo.rectangle(85.6, 53.98, 3.18, .3, "bottom_left")
        report = geo.verify(edges, outline, regions)
        if not report["valid"] or not geo.verify(expected, edges, regions)["valid"]:
            raise ValueError(f"Incorrect board perimeter: {report}")
        if any(abs(e.width-.3) > .001 for e in edges):
            raise ValueError("Incorrect stroke width")
        holes = {}
        for label, _, _, _, pad, _ in records(data("Pads6"), 6):
            name = label[1:].decode("ascii", "replace")
            if name not in ("MH1", "MH2", "MH3", "MH4"):
                continue
            x, y, *sizes = struct.unpack_from("<9i", pad, 13)
            if (name in holes or pad[0] != 74 or pad[60] != 1 or pad[49:52] != bytes([1, 1, 1])
                    or [round(s*geo.UNIT, 4) for s in sizes] != [5.2]*6+[2.2]):
                raise ValueError("Wrong or duplicate mounting pad "+name)
            holes[name] = tuple(round(v, 4) for v in mechanics.mm((x-ox, y-oy)))
        if holes != {"MH1": (4, 49.98), "MH2": (81.6, 49.98), "MH3": (81.6, 4), "MH4": (4, 4)}:
            raise ValueError(f"Incorrect mounting locations: {holes}")
        print(path, "PASS", report["max_deviation_mm"], "mm")
    finally:
        root = None
        if temporary:
            Path(temporary).unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    folder = parser.parse_args().root.resolve()
    for name in ("H7", "G", "SWITCH"):
        project = folder / ("SQ-T1S-ETH-"+name)
        board = project / "PCB.PcbDoc"
        if str(board).casefold() not in project_documents(project / (project.name+".PrjPcb")):
            raise ValueError("Missing local board reference")
        check(board)
