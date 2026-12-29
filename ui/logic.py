from __future__ import annotations

import shutil
import tempfile
import uuid
from contextlib import contextmanager
from itertools import islice
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
from ui.i18n import tr
from VBump.Basic import VBump, VBumpCollection, iter_csv, write_csv_rows, to_hdf5, vbump_dtype
from VBump.ExportVTP import write_vtp_blocks
from VBump.Layout import Layout
from VBump.DXFImport import DXFVBumpImporter
from VBump.Proxy import CHUNK_SIZE, FIELDS, chunks, write_proxy


class VBumpLogic:
    def __init__(self, proxy_dir: Path, log_callback: Callable[[str], None]):
        self.proxy_dir = proxy_dir
        self.log = log_callback
        self.proxy_dir.mkdir(parents=True, exist_ok=True)
        self.proxy_h5_path: str | None = None
        self.current_vbumps: VBumpCollection = VBumpCollection()
        self.layout: Layout | None = None
        self._dxf_importer = DXFVBumpImporter(log_callback=self.log)

    def next_proxy_path(self, stem: str) -> str:
        return str((self.proxy_dir / f"{stem}_{uuid.uuid4().hex}.h5").resolve())

    def activate(self, layout: Layout, path=None):
        markers = layout.markers()
        self.current_vbumps = markers
        self.layout = layout
        # A file path identifies the complete workspace only before edits.
        self.proxy_h5_path = path

    def set_active_proxy(self, path: str) -> None:
        self.activate(Layout.from_file(path), path)

    def require_layout(self):
        if self.layout is None:
            raise RuntimeError("No active proxy dataset.")
        return self.layout

    def appended(self, source: Layout, report=None):
        return self.layout.append(source, report) if self.layout is not None else source

    def build_proxy_from_csv(self, csv_path: str, report=None) -> str:
        target = self.next_proxy_path("load_csv")
        dtype = vbump_dtype()

        def blocks():
            rows = ((*b.p0(), *b.p1(), b.D, b.group) for b in iter_csv(csv_path))
            while True:
                block = np.fromiter(islice(rows, CHUNK_SIZE), dtype=dtype)
                if not len(block):
                    break
                yield block

        write_proxy(target, dtype, blocks(), report)
        return target

    def get_dxf_layers(self, dxf_path: str) -> dict[str, int]:
        return self._dxf_importer.get_layer_counts(dxf_path)

    def build_proxy_from_dxf(self, dxf_path: str, group: int, height: float, base_z: float, unit_scale: float, selected_layers: list[str] | None = None) -> str:
        self._dxf_importer.unit_scale = unit_scale
        self._dxf_importer.base_z = base_z
        vbumps, report = self._dxf_importer.import_file(dxf_path, group=group, height=height, selected_layers=selected_layers)
        self.log(tr("DXF – {:,} bumps, {}, {:,} diagnostics.",
                    len(vbumps), report.used_geometry, report.diagnostics_count))
        target = self.next_proxy_path("load_dxf")
        to_hdf5(target, vbumps, log_callback=lambda _: None)
        return target

    def copy_hdf5_to_proxy(self, src_path: str) -> str:
        target = self.next_proxy_path("load_h5")
        shutil.copy2(src_path, target)
        return target

    def _write_layout(self, layout, path, report):
        return write_proxy(path, layout.stats.dtype, layout.blocks(), report, expected=layout.stats.total)

    def grid_proxy(self, grid, group, z, height, report=None) -> str:
        """Explicit file export for callers outside the interactive editor."""
        layout = self.appended(Layout.grid(grid, group, z, height), report)
        path = self.next_proxy_path("grid")
        self._write_layout(layout, path, report)
        return path

    def array_source(self, report=None):
        return self.require_layout().stats

    def array_proxy(self, spec, stats=None, report=None) -> tuple[str, int]:
        layout = self.require_layout()
        if stats is not None and stats is not layout.stats:
            raise ValueError("Layout changed. Reopen the array dialog.")
        updated = layout.array(spec, report)
        path = self.next_proxy_path("array")
        return path, self._write_layout(updated, path, report)

    def copy_proxy_with_single_group(self, src_path: str, new_group: int) -> str:
        from VBump.Layout import Edit
        layout = Layout.from_file(src_path).edit(Edit(new_group=new_group))
        path = self.next_proxy_path("reassign_group")
        self._write_layout(layout, path, None)
        return path

    def iter_rows(self, report=None):
        layout = self.require_layout()
        written = 0
        for block in layout.blocks():
            for batch in chunks(block, 16_384):
                yield from batch[list(FIELDS)].tolist()
                written += len(batch)
                if report:
                    report(f"Saving CSV  {written:,} / {layout.stats.total:,}")

    @contextmanager
    def _destination(self, path):
        # Staging next to the destination keeps replace atomic across volumes.
        target = Path(path)
        if target.resolve() in (Path(src).resolve() for src in self.require_layout().paths):
            raise ValueError("Select a destination outside the active proxy file.")
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            staging = Path(folder) / "output"
            yield staging
            staging.replace(target)

    def save_csv(self, path, report=None):
        with self._destination(path) as staging:
            write_csv_rows(staging, self.iter_rows(report))

    def save_hdf5(self, path, report=None):
        with self._destination(path) as staging:
            if self.proxy_h5_path:
                # A pristine import may contain additional metadata.
                with open(self.proxy_h5_path, "rb") as src, staging.open("wb") as dst:
                    while data := src.read(4 << 20):
                        dst.write(data)
                        if report:
                            report(f"Saving HDF5  {dst.tell() / 2**20:,.1f} MiB")
            else:
                self._write_layout(self.require_layout(), staging, report)

    def save_vtp(self, path, report=None):
        with self._destination(path) as staging:
            layout = self.require_layout()
            write_vtp_blocks(layout.blocks(), layout.stats.total, staging, report=report)

    def materialize_current(self) -> VBumpCollection:
        if self.layout is None:
            return VBumpCollection()
        return VBumpCollection(
            (VBump(*row) for row in self.iter_rows()),
            bounding_box=self.current_vbumps.bounding_box,
            group_bounding_boxes=self.current_vbumps.group_bounding_boxes,
        )

    def current_source_count(self) -> int:
        return self.current_vbumps.source_count

    def replace_proxy(self, new_path: str, message: str) -> None:
        self.set_active_proxy(new_path)
        self.log(message)

    def compute_bounding_box(self, bumps: Iterable[VBump]) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
        points_x: list[float] = []
        points_y: list[float] = []
        points_z: list[float] = []
        for bump in bumps:
            points_x.extend([bump.x0, bump.x1])
            points_y.extend([bump.y0, bump.y1])
            points_z.extend([bump.z0, bump.z1])
        if not points_x:
            return None
        return (
            (min(points_x), min(points_y), min(points_z)),
            (max(points_x), max(points_y), max(points_z)),
        )
