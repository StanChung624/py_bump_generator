"""Lazy desktop workspace. Sources are immutable, edits replay on bounded blocks."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import chain
from typing import Callable, Iterable

import h5py
import numpy as np

from VBump.Array import ArraySpec, array_blocks, inspect_layout
from VBump.Basic import VBumpCollection, _markers_from_bbox, vbump_dtype
from VBump.CreateRectangularArea import grid_blocks
from VBump.Proxy import CHUNK_SIZE, LayoutStats, chunks


@dataclass(frozen=True)
class Edit:
    group: int | None = None
    diameter: float | None = None
    height: float | None = None
    delta: tuple[float, float, float] | None = None
    duplicate: bool = False
    new_group: int | None = None
    delete: bool = False

    def targets(self, stats):
        mapping = {}
        next_id = max(stats.counts, default=0) + 1
        for gid in stats.counts:
            if self.group is not None and gid != self.group:
                continue
            target = self.new_group
            if self.duplicate and self.group is None and target is None:
                target = next_id
                next_id += 1
            mapping[gid] = gid if target is None else target
        limits = np.iinfo(stats.dtype["group"])
        if any(not limits.min <= gid <= limits.max for gid in mapping.values()):
            raise ValueError("New group IDs would exceed the file's integer range.")
        return mapping

    def blocks(self, source, mapping):
        keys = np.array(sorted(mapping))
        values = np.array([mapping[key] for key in keys])
        for block in source:
            selected = np.ones(len(block), dtype=bool) if self.group is None else block["group"] == self.group
            if self.delete:
                yield block[~selected]
                continue
            if self.duplicate:
                repeats = 1 + selected
                target = np.cumsum(repeats)[selected] - 1
                block = np.repeat(block, repeats)
            else:
                target = selected
            if self.delta is not None:
                for axis, delta in zip("xyz", self.delta):
                    for end in ("0", "1"):
                        block[axis + end][target] += delta
            if self.diameter is not None:
                block["D"][target] = self.diameter
            if self.height is not None:
                delta = [block[a + "1"] - block[a + "0"] for a in "xyz"]
                length = np.sqrt(sum(d * d for d in delta))
                mask = selected & (length != 0)
                scale = self.height / length[mask]
                for axis, d in zip("xyz", delta):
                    block[axis + "1"][mask] = block[axis + "0"][mask] + scale * d[mask]
            if self.new_group is not None or self.duplicate:
                block["group"][target] = values[np.searchsorted(keys, block["group"][target])]
            yield from chunks(block)

    def summary(self, stats, mapping):
        updated = LayoutStats(stats.dtype)
        for gid, count in stats.counts.items():
            box, centers, levels = stats.boxes[gid], stats.centers[gid], stats.levels[gid]
            if gid not in mapping or self.duplicate:
                updated.include(gid, count, box, centers, levels)
            if gid not in mapping or self.delete:
                continue
            shift = self.delta or (0., 0., 0.)
            box, centers = box + shift, centers + shift
            if levels is not None:
                levels = tuple(z + shift[2] for z in levels)
            if self.diameter is not None:
                box[0, :2] = centers[0, :2] - self.diameter / 2
                box[1, :2] = centers[1, :2] + self.diameter / 2
            if self.height is not None:
                if levels is None:
                    # Tilted or mixed-height segments need their actual endpoints.
                    return None
                z0, z1 = levels
                dz = z1 - z0
                if dz:
                    z1 = z0 + (self.height / (dz * dz) ** .5) * dz
                levels = (z0, z1)
                box[:, 2] = centers[:, 2] = sorted(levels)
            updated.include(mapping[gid], count, box, centers, levels)
        return updated


@dataclass(frozen=True)
class Layout:
    stats: LayoutStats
    blocks: Callable[[], Iterable[np.ndarray]]
    paths: tuple[str, ...] = ()

    @classmethod
    def from_file(cls, path, report=None):
        def read():
            with h5py.File(path, "r") as handle:
                yield from chunks(handle["vbump"])
        return cls(inspect_layout(path, report), read, (str(path),))

    @classmethod
    def grid(cls, grid, group, z, height):
        stats = LayoutStats(vbump_dtype())
        levels = z, z + height
        lo, hi = grid.bounds
        box = np.array([(*lo, min(levels)), (*hi, max(levels))], dtype=float)
        centers = box.copy()
        for i, axis in enumerate((grid.x, grid.y)):
            centers[:, i] = sorted((axis.first, axis.last))
        stats.include(group, grid.size, box, centers, levels)
        return cls(stats, lambda: grid_blocks(grid, group, z, height))

    def append(self, other, report=None):
        dtype = self.stats.dtype
        if dtype != other.stats.dtype:
            def convert(read=other.blocks):
                for rows in read():
                    yield rows[list(dtype.names)].astype(dtype)
            other = Layout(_scan(convert, dtype, report), convert, other.paths)
        stats = LayoutStats(dtype)
        stats.extend(self.stats)
        stats.extend(other.stats)
        return Layout(stats, lambda: chain(self.blocks(), other.blocks()), self.paths + other.paths)

    def array(self, spec: ArraySpec, report=None):
        before = self.stats
        expected = spec.validate(before)
        stats = LayoutStats(before.dtype)
        selected = sorted(before.counts) if spec.group is None else [spec.group]
        ranks = {gid: rank for rank, gid in enumerate(selected)}
        first_id = max(before.counts) + 1
        shift = np.array([(spec.columns - 1) * spec.x_pitch, (spec.rows - 1) * spec.y_pitch, 0.])
        extremes = np.stack((np.minimum(shift, 0), np.maximum(shift, 0)))
        for gid, count in before.counts.items():
            box, centers, levels = before.boxes[gid], before.centers[gid], before.levels[gid]
            if gid not in ranks:
                stats.include(gid, count, box, centers, levels)
            elif not spec.new_groups:
                stats.include(gid, count * spec.placements, box + extremes, centers + extremes, levels)
            else:
                stats.include(gid, count, box, centers, levels)
                for cell in range(1, spec.placements):
                    if report and cell % 1024 == 0:
                        report(f"Computing group bounds  {stats.total:,} / {expected:,}")
                    y, x = divmod(cell, spec.columns)
                    offset = (x * spec.x_pitch, y * spec.y_pitch, 0.)
                    target = first_id + (cell - 1) * len(selected) + ranks[gid]
                    stats.include(target, count, box + offset, centers + offset, levels)
        return Layout(stats, lambda: array_blocks(self.blocks(), spec, before), self.paths)

    def edit(self, edit: Edit, report=None):
        mapping = edit.targets(self.stats)
        def stream():
            return edit.blocks(self.blocks(), mapping)
        stats = edit.summary(self.stats, mapping)
        if stats is None:
            stats = _scan(stream, self.stats.dtype, report)
        return Layout(stats, stream, self.paths)

    def markers(self):
        def as_tuple(box):
            return tuple(map(tuple, box.tolist()))
        boxes = {gid: as_tuple(box) for gid, box in self.stats.boxes.items()}
        bounds = as_tuple(self.stats.bounds) if self.stats.total else None
        return VBumpCollection(
            (b for gid, box in boxes.items() for b in _markers_from_bbox(*box, gid)),
            bounding_box=bounds, group_bounding_boxes=boxes,
            source_count=self.stats.total, is_bounding_box_only=True,
        )


def _scan(blocks, dtype, report):
    stats = LayoutStats(dtype)
    for block in blocks():
        stats.add(block)
        if report:
            report(f"Reading layout  {stats.total:,}")
    return stats
