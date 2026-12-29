"""Bounded-memory operations on the GUI's structured HDF5 rows."""

from collections.abc import Iterable, Iterator
from pathlib import Path

import h5py
import numpy as np

CHUNK_SIZE = 65_536
FIELDS = ("x0", "y0", "z0", "x1", "y1", "z1", "D", "group")


def chunks(dataset: h5py.Dataset, chunk_size: int = CHUNK_SIZE) -> Iterator[np.ndarray]:
    for start in range(0, len(dataset), chunk_size):
        yield dataset[start:start + chunk_size]


class LayoutStats:
    """Actual counts and radius-inclusive bounds, including files without metadata."""

    def __init__(self, dtype):
        self.dtype = dtype
        self.total = 0
        self.counts: dict[int, int] = {}
        self.boxes: dict[int, np.ndarray] = {}
        self.bounds = None
        self.centers = {}
        self.levels = {}

    def include(self, gid, count, box, centers, levels):
        """Combine independent contributions in first-occurrence order.

        Keep axis bounds without radii for diameter edits. Uniform vertical
        groups also have a known Z pair, allowing an exact height update.
        """
        if not np.isfinite(box).all():
            raise ValueError("Bump bounds must be finite.")
        self.total += count
        if gid in self.counts:
            self.counts[gid] += count
            for existing, extra in ((self.boxes[gid], box), (self.centers[gid], centers)):
                existing[0] = np.minimum(existing[0], extra[0])
                existing[1] = np.maximum(existing[1], extra[1])
            if self.levels[gid] != levels:
                self.levels[gid] = None
        else:
            self.counts[gid] = count
            self.boxes[gid] = box.copy()
            self.centers[gid] = centers.copy()
            self.levels[gid] = levels
        if self.bounds is None:
            self.bounds = box.copy()
        self.bounds[0] = np.minimum(self.bounds[0], box[0])
        self.bounds[1] = np.maximum(self.bounds[1], box[1])

    def extend(self, other):
        for gid, count in other.counts.items():
            self.include(gid, count, other.boxes[gid], other.centers[gid], other.levels[gid])

    def add(self, rows: np.ndarray):
        if not len(rows):
            return
        groups = rows["group"]
        if groups.min() != groups.max():
            order = np.argsort(groups, kind="stable")
            rows = rows[order]
            groups = rows["group"]
            starts = np.r_[0, np.flatnonzero(groups[1:] != groups[:-1]) + 1]
        else:
            starts = np.array([0])
            order = starts
        sizes = np.diff(np.append(starts, len(rows)))
        radius = rows["D"].astype(np.float64) / 2
        boxes = np.empty((len(starts), 2, 3))
        centers = np.empty_like(boxes)
        vertical = (rows["x0"] == rows["x1"]) & (rows["y0"] == rows["y1"])
        for i, axis in enumerate("xyz"):
            a, b = rows[axis + "0"], rows[axis + "1"]
            lo, hi = np.minimum(a, b), np.maximum(a, b)
            centers[:, 0, i] = np.minimum.reduceat(lo, starts)
            centers[:, 1, i] = np.maximum.reduceat(hi, starts)
            if i < 2:
                boxes[:, 0, i] = np.minimum.reduceat(lo - radius, starts)
                boxes[:, 1, i] = np.maximum.reduceat(hi + radius, starts)
            else:
                boxes[:, :, i] = centers[:, :, i]
        uniform = np.logical_and.reduceat(vertical, starts)
        for field in ("z0", "z1"):
            values = rows[field]
            uniform &= np.minimum.reduceat(values, starts) == np.maximum.reduceat(values, starts)
        for k in np.argsort(order[starts]):
            start = starts[k]
            levels = (float(rows["z0"][start]), float(rows["z1"][start])) if uniform[k] else None
            self.include(int(groups[start]), int(sizes[k]), boxes[k], centers[k], levels)

    def write(self, handle, report=None):
        if self.total:
            handle["vbump"].attrs["bounding_box"] = self.bounds
        groups = handle.create_group("groups")
        for i, gid in enumerate(sorted(self.boxes)):
            if report and i % 256 == 0:
                report(f"Writing group bounds  {i:,} / {len(self.boxes):,}")
            groups.create_group(str(gid)).attrs["bounding_box"] = self.boxes[gid]


def write_proxy(path: str, dtype, blocks: Iterable[np.ndarray], report=None, *, expected=None) -> int:
    """Only write to a new workspace path. Discard partial results on failure."""
    stats = LayoutStats(dtype)
    handle = h5py.File(path, "x")
    try:
        with handle:
            out = handle.create_dataset(
                "vbump", shape=(expected or 0,), maxshape=(None,), dtype=dtype,
                chunks=(8192,), compression="gzip", compression_opts=1,
            )
            for rows in blocks:
                if not len(rows):
                    continue
                start = stats.total
                stats.add(rows)
                if expected is None:
                    out.resize((stats.total,))
                out[start:stats.total] = rows
                if report:
                    suffix = f" / {expected:,}" if expected is not None else ""
                    report(f"Writing bumps  {stats.total:,}{suffix}")
            if expected is not None and stats.total != expected:
                raise ValueError("Group contents changed. Reopen the array dialog.")
            stats.write(handle, report)
    except Exception:
        Path(path).unlink(missing_ok=True)
        raise
    return stats.total
