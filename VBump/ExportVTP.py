"""Stream the existing inline-binary VTK XML format with bounded memory."""

from __future__ import annotations

import base64
import struct
from itertools import islice
from pathlib import Path
from tempfile import SpooledTemporaryFile

import numpy as np

from VBump.Basic import VBump, vbump_dtype
from VBump.Proxy import CHUNK_SIZE, FIELDS

# The current format prefixes each payload with its UInt32 byte count.
MAX_VTP_ROWS = (2**32 - 1) // (6 * 4)


def _binary(output, size, pieces):
    """Keep the header and payload in one base64 stream, padding only at EOF."""
    tail = struct.pack("<I", size)
    for raw in pieces:
        data = tail + raw
        end = len(data) - len(data) % 3
        output.write(base64.b64encode(data[:end]).decode("ascii"))
        tail = data[end:]
    if tail:
        output.write(base64.b64encode(tail).decode("ascii"))


def write_vtp_blocks(blocks, count, out_path, *, include_point_data=False, report=None):
    if count > MAX_VTP_ROWS:
        raise ValueError("Too many bumps for the VTP 32-bit byte count. Save as HDF5 or CSV.")
    with (Path(out_path).open("w", encoding="utf-8") as out,
          SpooledTemporaryFile(max_size=4 << 20) as diameters,
          SpooledTemporaryFile(max_size=4 << 20) as groups):

        def points():
            written = 0
            for block in blocks:
                if not len(block):
                    continue
                coords = np.empty((len(block), 6), dtype="<f4")
                with np.errstate(over="raise"):
                    for i, field in enumerate(FIELDS[:6]):
                        coords[:, i] = block[field]
                    diameters.write(block["D"].astype("<f4").tobytes())
                ids = block["group"]
                if int(ids.min()) < -(2**31) or int(ids.max()) >= 2**31:
                    raise ValueError("Group must fit in a signed 32-bit integer.")
                groups.write(ids.astype("<i4").tobytes())
                written += len(block)
                yield coords.tobytes()
                if report:
                    report(f"Writing VTP points  {written:,} / {count:,}")
            if written != count:
                raise ValueError("Unexpected VTP row count.")

        def attributes(stream, repeat):
            stream.seek(0)
            while raw := stream.read(4 * CHUNK_SIZE):
                if report:
                    report(f"Writing VTP attributes  {stream.tell() // 4:,} / {count:,}")
                yield np.repeat(np.frombuffer(raw, dtype="<u4"), 2).tobytes() if repeat else raw

        def indices(offsets):
            for start in range(0, count, CHUNK_SIZE):
                end = min(start + CHUNK_SIZE, count)
                if report:
                    report(f"Writing VTP lines  {end:,} / {count:,}")
                if offsets:
                    yield np.arange(2 * start + 2, 2 * end + 2, 2, dtype="<i4").tobytes()
                else:
                    yield np.arange(2 * start, 2 * end, dtype="<i4").tobytes()

        def data_array(description, size, pieces, indent=8):
            space = " " * indent
            out.write(f'{space}<DataArray {description} format="binary" encoding="base64">\n{space}  ')
            _binary(out, size, pieces)
            out.write(f"\n{space}</DataArray>\n")

        def fields(repeat):
            size = count * (8 if repeat else 4)
            indent = 6 if repeat else 8
            data_array('type="Float32" Name="D" NumberOfComponents="1"',
                       size, attributes(diameters, repeat), indent)
            data_array('type="Int32" Name="group" NumberOfComponents="1"',
                       size, attributes(groups, repeat), indent)

        out.write(f'''<?xml version="1.0"?>
<VTKFile type="PolyData" version="0.1" byte_order="LittleEndian">
  <PolyData>
    <Piece NumberOfPoints="{2*count}" NumberOfLines="{count}">
      <Points>
''')
        data_array('type="Float32" NumberOfComponents="3"', count * 24, points())
        out.write("      </Points>\n")
        if include_point_data:
            out.write("\n    <PointData>\n")
            fields(True)
            out.write("    </PointData>\n")
        out.write("\n      <CellData>\n")
        fields(False)
        out.write("      </CellData>\n\n      <Lines>\n")
        data_array('type="Int32" Name="connectivity"', count * 8, indices(False))
        data_array('type="Int32" Name="offsets"', count * 4, indices(True))
        out.write("      </Lines>\n    </Piece>\n  </PolyData>\n</VTKFile>\n")


def write_vbumps_vtp(vbumps: list[VBump], out_path: str | Path, *, include_point_data=False):
    """Compatibility entry point for callers that already have a list."""
    def blocks():
        rows = ((*b.p0(), *b.p1(), b.D, b.group) for b in vbumps)
        for _ in range(0, len(vbumps), CHUNK_SIZE):
            yield np.fromiter(islice(rows, CHUNK_SIZE), dtype=vbump_dtype())
    write_vtp_blocks(blocks(), len(vbumps), out_path, include_point_data=include_point_data)
