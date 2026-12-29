"""Rectangular translation of an existing bump layout."""

from __future__ import annotations

import math
from dataclasses import dataclass

import h5py
import numpy as np

from VBump.Proxy import CHUNK_SIZE, FIELDS, LayoutStats, chunks, write_proxy


@dataclass(frozen=True)
class ArraySpec:
    columns: int
    rows: int
    x_pitch: float
    y_pitch: float
    group: int | None = None
    new_groups: bool = False

    @property
    def placements(self) -> int:
        return self.columns * self.rows

    def validate(self, stats: LayoutStats) -> int:
        """Return the final workspace row count, including unselected originals."""
        if not stats.total:
            raise ValueError("Load or create bumps before making an array.")
        if self.group is not None and self.group not in stats.counts:
            raise ValueError("The selected group is empty.")
        bounds = stats.bounds if self.group is None else stats.boxes[self.group]
        for i, (axis, count, step) in enumerate((
            ("X", self.columns, self.x_pitch), ("Y", self.rows, self.y_pitch)
        )):
            if type(count) is not int or count < 1:
                raise ValueError(f"{axis} count must be a positive integer.")
            if not math.isfinite(step) or (count > 1 and step == 0):
                raise ValueError(f"Enter a finite, non-zero {axis} pitch for repeated positions.")
            shift = (count - 1) * step
            low, high = map(float, bounds[:, i])
            extent = max(abs(low + shift), abs(high + shift), abs(low), abs(high))
            precision = np.finfo(stats.dtype[axis.lower() + "0"])
            if not math.isfinite(extent) or extent > float(precision.max):
                raise ValueError(f"{axis} coordinates are out of range.")
            if count > 1 and extent + abs(step) == extent:
                raise ValueError(f"{axis} spacing is too small at these coordinates.")
        if self.placements == 1:
            raise ValueError("Increase columns or rows to create at least one copy.")
        selected = stats.total if self.group is None else stats.counts[self.group]
        total = stats.total + (self.placements - 1) * selected
        if total > (2**63 - 1) // stats.dtype.itemsize:
            raise ValueError("Array is too large to store.")
        if self.new_groups:
            group_count = len(stats.counts) if self.group is None else 1
            last_id = max(stats.counts) + (self.placements - 1) * group_count
            if last_id > np.iinfo(stats.dtype["group"]).max:
                raise ValueError("New group IDs would exceed the file's integer range.")
        return total


def inspect_layout(src_path: str, report=None) -> LayoutStats:
    with h5py.File(src_path, "r") as source:
        dataset = source["vbump"]
        dtype = dataset.dtype
        if (dataset.ndim != 1 or not set(FIELDS).issubset(dtype.names or ())
                or any(dtype[f].kind != "f" for f in FIELDS[:-1]) or dtype["group"].kind not in "iu"):
            raise ValueError("Expected floating point coordinates, diameter and integer group IDs.")
        stats = LayoutStats(dtype)
        for block in chunks(dataset):
            stats.add(block)
            if report:
                report(f"Reading layout  {stats.total:,} / {len(dataset):,}")
        return stats


def array_blocks(blocks, spec, stats, chunk_size=CHUNK_SIZE):
    # Keep the same source order as Move/Duplicate. Expand each selected row
    # in X-fastest order. Even one bump with millions of copies stays bounded.
    if spec.new_groups:
        groups = np.array(sorted(stats.counts) if spec.group is None else [spec.group])
        first_id = max(stats.counts) + 1
    for source in blocks:
        if spec.group is None:
            length = len(source) * spec.placements
        else:
            selected = source["group"] == spec.group
            if not selected.any():
                yield source
                continue
            ends = np.cumsum(np.where(selected, spec.placements, 1), dtype=np.int64)
            starts = np.r_[0, ends[:-1]]
            length = int(ends[-1])
        for start in range(0, length, chunk_size):
            pos = np.arange(start, min(start + chunk_size, length), dtype=np.int64)
            if spec.group is None:
                indices, cell = np.divmod(pos, spec.placements)
            else:
                indices = np.searchsorted(ends, pos, side="right")
                cell = pos - starts[indices]
            block = source[indices]
            y, x = np.divmod(cell, spec.columns)
            for axis, offset in (("x", x * spec.x_pitch), ("y", y * spec.y_pitch)):
                for end in ("0", "1"):
                    field = block[axis + end]
                    np.add(field, offset, out=field, where=offset != 0)
            if spec.new_groups:
                mask = cell != 0
                group_index = np.searchsorted(groups, block["group"][mask])
                block["group"][mask] = first_id + (cell[mask] - 1) * len(groups) + group_index
            yield block


def create_array(src_path, dst_path, spec: ArraySpec, *, stats=None, report=None, chunk_size=CHUNK_SIZE):
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive.")
    if stats is None:
        stats = inspect_layout(src_path, report)
    expected = spec.validate(stats)
    with h5py.File(src_path, "r") as source:
        dataset = source["vbump"]
        if len(dataset) != stats.total or dataset.dtype != stats.dtype:
            raise ValueError("Layout changed. Reopen the array dialog.")
        blocks = array_blocks(chunks(dataset, chunk_size), spec, stats, chunk_size)
        return write_proxy(dst_path, dataset.dtype, blocks, report, expected=expected)
