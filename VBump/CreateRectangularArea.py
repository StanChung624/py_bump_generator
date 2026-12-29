from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Tuple

from VBump.Basic import VBump, _require_h5py, _require_numpy, vbump_dtype
from VBump.ExportWDL import AABB

def _emit_log(
    callback: Callable[[str], None] | None,
    message: str,
    *,
    flush: bool = False,
) -> None:
    """Send progress or completion messages to the provided logger or stdout."""
    if callback:
        callback(message)
    else:
        print(message, flush=flush)


def _rectangular_bounds(
    p0: Tuple[float],
    p1: Tuple[float],
    z: float,
    height: float,
) -> Tuple[float, float, float, float, float, float]:
    """Return axis-aligned bounds for a rectangular column defined by p0/p1 and z/height."""
    xmin = p0[0] if p0[0] < p1[0] else p1[0]
    ymin = p0[1] if p0[1] < p1[1] else p1[1]
    xmax = p0[0] if p0[0] > p1[0] else p1[0]
    ymax = p0[1] if p0[1] > p1[1] else p1[1]
    zmin = z if z <= z + height else z + height
    zmax = z + height if z <= z + height else z
    return xmin, ymin, zmin, xmax, ymax, zmax


def bounding_box_vbumps_for_rectangular_area(
    p0: Tuple[float],
    p1: Tuple[float],
    z: float,
    height: float,
    diameter: float,
    group: int,
) -> list[VBump]:
    """Represent the rectangular area with two VBumps aligned to opposite vertical edges."""
    xmin, ymin, zmin, xmax, ymax, zmax = _rectangular_bounds(p0, p1, z, height)
    corner_a = VBump.from_coords(xmin, ymin, zmin, xmin, ymin, zmax, diameter, group)
    corner_b = VBump.from_coords(xmax, ymax, zmin, xmax, ymax, zmax, diameter, group)
    aabb = AABB()
    aabb.add(corner_a)
    aabb.add(corner_b)
    edges = aabb.edges_as_vbumps()
    if len(edges) >= 12:
        # Pick two opposite vertical edges to outline the bounding box succinctly.
        return [edges[8], edges[10]]
    return [corner_a, corner_b]


def normalize_rectangular_area_from_counts(
    p0: Tuple[float],
    p1: Tuple[float],
    x_num: int,
    y_num: int,
) -> Tuple[Tuple[float, float], Tuple[float, float], float, float]:
    """Normalize count-based inputs into explicit bounds and pitch distances."""
    if x_num <= 0 or y_num <= 0:
        raise ValueError("Counts must be positive numbers.")
    x_pitch = abs(p1[0] - p0[0]) / (x_num-1) if x_num > 1 else 0.0
    y_pitch = abs(p1[1] - p0[1]) / (y_num-1) if y_num > 1 else 0.0
    return p0, p1, x_pitch, y_pitch


@dataclass(frozen=True)
class GridAxis:
    first: float
    last: float
    step: float
    count: int
    remainder: float

    def coordinate(self, index: int) -> float:
        return self.last if index == self.count - 1 else self.first + index * self.step


@dataclass(frozen=True)
class GridLayout:
    x: GridAxis
    y: GridAxis
    diameter: float

    @property
    def size(self) -> int:
        return self.x.count * self.y.count

    @property
    def bounds(self):
        r = self.diameter / 2
        return (tuple(min(a.first, a.last) - r for a in (self.x, self.y)),
                tuple(max(a.first, a.last) + r for a in (self.x, self.y)))


def _axis(start, end, value, radius, by_count, name):
    direction = 1 if end >= start else -1
    first = start + direction * radius
    limit = end - direction * radius
    span = direction * (limit - first)
    # Allow a few ULPs for subtracting the two radii from decimal coordinates.
    tol = 4 * max(math.ulp(v) for v in (start, end, radius))
    if not math.isfinite(span):
        raise ValueError(f"{name} range is too large.")
    if span < -tol or (radius > 0 and start == end):
        raise ValueError(f"{name} outer span must be at least one diameter.")
    if abs(span) <= tol and radius:
        limit, span = first, 0.0

    if by_count:
        if type(value) is not int or value < 1:
            raise ValueError(f"{name} count must be a positive integer.")
        if value > 1 and span == 0:
            raise ValueError(f"Use one bump or increase the {name} span.")
        count = value
        step = (limit - first) / (count - 1) if count > 1 else 0.0
        last = limit if count > 1 else first
    else:
        if value < 0 or not math.isfinite(value):
            raise ValueError(f"{name} pitch must be finite and non-negative.")
        intervals = span / value if value else 0.0
        if not math.isfinite(intervals) or intervals >= 2**53:
            raise ValueError(f"{name} pitch is too small for this range.")
        nearest = round(intervals)
        aligned = nearest > 0 and abs(nearest * value - span) <= max(tol, 4 * math.ulp(span))
        count = (nearest if aligned else math.floor(intervals)) + 1
        step = direction * value
        last = limit if aligned else first + (count - 1) * step
    if count > 1 and (first + step == first or last - step == last):
        raise ValueError(f"{name} spacing is too small at these coordinates.")
    return GridAxis(first, last, step, count, abs(limit - last))


def resolve_grid(p0, p1, x_value, y_value, diameter, *, by_count, outer_edges=False) -> GridLayout:
    """Resolve the actual centers once for the 2D preview and both writers."""
    if not all(math.isfinite(v) for v in (*p0, *p1, diameter)) or diameter < 0:
        raise ValueError("Use finite coordinates and a non-negative diameter.")
    radius = diameter / 2 if outer_edges else 0.0
    layout = GridLayout(
        _axis(p0[0], p1[0], x_value, radius, by_count, "X"),
        _axis(p0[1], p1[1], y_value, radius, by_count, "Y"),
        diameter,
    )
    if layout.size > (2**63 - 1) // 60 or not all(math.isfinite(v) for p in layout.bounds for v in p):
        raise ValueError("Grid is too large to store.")
    return layout


def estimate_rectangular_area_XY_by_pitch_count(p0, p1, x_pitch, y_pitch) -> int:
    return resolve_grid(p0, p1, x_pitch, y_pitch, 0, by_count=False).size


def estimate_rectangular_area_XY_by_number_count(x_num: int, y_num: int) -> int:
    if x_num < 0 or y_num < 0:
        raise ValueError("Counts must be non-negative.")
    return x_num * y_num


def _create_grid(layout, group, z, height, log_callback):
    result = []
    for ix in range(layout.x.count):
        x = layout.x.coordinate(ix)
        for iy in range(layout.y.count):
            y = layout.y.coordinate(iy)
            result.append(VBump(x, y, z, x, y, z + height, layout.diameter, group))
    _emit_log(log_callback, f"Successfully created {len(result)} vbumps.")
    return result


def create_rectangular_area_XY_by_pitch(
    p0, p1, x_pitch, y_pitch, diameter, group, z, height, log_callback=None, *, outer_edges=False
):
    grid = resolve_grid(p0, p1, x_pitch, y_pitch, diameter, by_count=False, outer_edges=outer_edges)
    return _create_grid(grid, group, z, height, log_callback)


def create_rectangular_area_XY_by_number(
    p0, p1, x_num, y_num, diameter, group, z, height, log_callback=None, *, outer_edges=False
):
    grid = resolve_grid(p0, p1, x_num, y_num, diameter, by_count=True, outer_edges=outer_edges)
    return _create_grid(grid, group, z, height, log_callback)


def grid_blocks(grid, group, z, height, chunk_size=65_536):
    """Yield independent blocks so later edits cannot affect the next batch."""
    np = _require_numpy()
    dtype = vbump_dtype()
    chunk_len = min(chunk_size, grid.size)
    for start in range(0, grid.size, chunk_len):
        end = min(grid.size, start + chunk_len)
        rows = np.empty(end - start, dtype=dtype)
        rows["z0"], rows["z1"] = z, z + height
        rows["D"], rows["group"] = grid.diameter, group
        ix, iy = np.divmod(np.arange(start, end, dtype=np.int64), grid.y.count)
        for field, axis, indices in (("x", grid.x, ix), ("y", grid.y, iy)):
            coords = axis.first + indices * axis.step
            coords[indices == axis.count - 1] = axis.last
            rows[field + "0"] = rows[field + "1"] = coords
        yield rows


def write_grid(
    filepath: str,
    grid: GridLayout,
    group: int,
    z: float,
    height: float,
    *,
    chunk_size: int = 65_536,
    compression: str | int | None = "gzip",
    progress: bool = True,
    progress_interval: int | None = None,
    log_callback: Callable[[str], None] | None = None,
) -> int:
    """Stream the resolved grid in X-major, Y-fastest order."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive.")
    if not all(math.isfinite(v) for v in (z, height, z + height)):
        raise ValueError("Use finite Z coordinates and height.")
    if not -(2**31) <= group < 2**31:
        raise ValueError("Group must fit in a signed 32-bit integer.")
    h5py, np = _require_h5py(), _require_numpy()
    dtype = vbump_dtype()
    chunk_len = min(chunk_size, grid.size)
    interval = max(1, progress_interval or grid.size // 100)
    last_report = 0
    with h5py.File(filepath, "w") as handle:
        dset = handle.create_dataset(
            "vbump", shape=(grid.size,), maxshape=(None,), dtype=dtype,
            compression=compression, chunks=(chunk_len,),
        )
        start = 0
        for rows in grid_blocks(grid, group, z, height, chunk_len):
            end = start + len(rows)
            dset[start:end] = rows
            start = end
            if progress and (end - last_report >= interval or end == grid.size):
                _emit_log(log_callback, f"... {end}/{grid.size} ({end/grid.size:.1%})", flush=True)
                last_report = end
        lower, upper = grid.bounds
        bbox = np.array([(*lower, min(z, z + height)), (*upper, max(z, z + height))], dtype=np.float64)
        dset.attrs["bounding_box"] = bbox
        handle.create_group(f"groups/{group}").attrs["bounding_box"] = bbox
    _emit_log(log_callback, f"Streamed {grid.size} vbumps into '{filepath}'.")
    return grid.size


def create_rectangular_area_XY_by_pitch_to_hdf5(
    filepath, p0, p1, x_pitch, y_pitch, diameter, group, z, height, *, outer_edges=False, **options
) -> int:
    grid = resolve_grid(p0, p1, x_pitch, y_pitch, diameter, by_count=False, outer_edges=outer_edges)
    return write_grid(filepath, grid, group, z, height, **options)


def create_rectangular_area_XY_by_number_to_hdf5(
    filepath, p0, p1, x_num, y_num, diameter, group, z, height, *, outer_edges=False, **options
) -> int:
    grid = resolve_grid(p0, p1, x_num, y_num, diameter, by_count=True, outer_edges=outer_edges)
    return write_grid(filepath, grid, group, z, height, **options)


if __name__ == "__main__":

    stats = create_rectangular_area_XY_by_number_to_hdf5(
        filepath='large_test.h5',
        p0 = (0,0), p1= (100, 100),
        x_num=20_000, y_num=20_000,
        group=1, height=1,
        diameter= 0.15, z=0)
