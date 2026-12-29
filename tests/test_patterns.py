import math
import tempfile
import unittest
from concurrent.futures import CancelledError
from pathlib import Path
from unittest.mock import patch

import h5py
import numpy as np

from VBump.Array import ArraySpec, create_array, inspect_layout
from VBump.Basic import VBump, load_hdf5, to_csv, to_hdf5
from VBump.CreateRectangularArea import (
    create_rectangular_area_XY_by_number, create_rectangular_area_XY_by_number_to_hdf5,
    create_rectangular_area_XY_by_pitch_to_hdf5, resolve_grid,
)
from ui.logic import VBumpLogic


def quiet(_):
    pass


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.dest = self.folder / "out.h5"
        self.logic = VBumpLogic(self.folder, quiet)

    def assert_schema(self, path, expected):
        with h5py.File(path) as f:
            self.assertEqual(set(f), {"vbump", "groups"})
            ds = f["vbump"]
            self.assertEqual(ds.dtype.names, ("x0", "y0", "z0", "x1", "y1", "z1", "D", "group"))
            self.assertEqual([ds.dtype[n].str for n in ds.dtype.names], ["<f8"] * 7 + ["<i4"])
            self.assertEqual(ds.compression, "gzip")
            self.assertEqual(ds.shape, (len(expected),))
            self.assertEqual(set(ds.attrs), {"bounding_box"})
            self.assertEqual(set(f["groups"]), {str(b.group) for b in expected})

            def check_bounds(node, bumps):
                lo = [min(min(b.x0, b.x1) - b.D / 2 for b in bumps),
                      min(min(b.y0, b.y1) - b.D / 2 for b in bumps),
                      min(min(b.z0, b.z1) for b in bumps)]
                hi = [max(max(b.x0, b.x1) + b.D / 2 for b in bumps),
                      max(max(b.y0, b.y1) + b.D / 2 for b in bumps),
                      max(max(b.z0, b.z1) for b in bumps)]
                np.testing.assert_allclose(node.attrs["bounding_box"], [lo, hi])

            check_bounds(ds, expected)
            for gid, group in f["groups"].items():
                check_bounds(group, [b for b in expected if b.group == int(gid)])
        self.assertEqual(load_hdf5(path, log_callback=quiet), expected)


class GridTest(WorkspaceTest):
    def test_decimal_counts_keep_both_centers(self):
        for length, count in ((100, 12), (10, 30)):
            args = ((0, 0), (length, 0), count, 1, .2, 7, 4, -2)
            bumps = create_rectangular_area_XY_by_number(*args, log_callback=quiet)
            self.assertEqual(len(bumps), count)
            self.assertEqual(bumps[0].x0, 0)
            self.assertEqual(bumps[-1].x0, length)
            n = create_rectangular_area_XY_by_number_to_hdf5(
                self.dest, *args, chunk_size=4, log_callback=quiet
            )
            self.assertEqual(n, count)
            self.assert_schema(self.dest, bumps)

    def test_reverse_outer_edges(self):
        n = create_rectangular_area_XY_by_number_to_hdf5(
            self.dest, (100, 0), (0, 50), 3, 2, 10, 1, 0, 5,
            outer_edges=True, log_callback=quiet,
        )
        self.assertEqual(n, 6)
        self.assert_schema(self.dest, [
            VBump(x, y, 0, x, y, 5, 10, 1) for x in (95, 50, 5) for y in (5, 45)
        ])

    def test_pitch_remainder_and_single_axis(self):
        grid = resolve_grid((0, 10), (100, 0), 20, 0, 10, by_count=False, outer_edges=True)
        self.assertEqual((grid.x.first, grid.x.last, grid.x.remainder), (5, 85, 10))
        self.assertEqual((grid.y.first, grid.y.last, grid.y.count), (5, 5, 1))
        create_rectangular_area_XY_by_pitch_to_hdf5(
            self.dest, (0, 10), (100, 0), 20, 0, 10, 1, 0, 1,
            outer_edges=True, chunk_size=2, log_callback=quiet,
        )
        self.assert_schema(self.dest, [VBump(x, 5, 0, x, 5, 1, 10, 1) for x in (5, 25, 45, 65, 85)])

    def test_decimal_pitch_and_direction(self):
        grid = resolve_grid((.3, 9), (0, -1), .1, 0, .1, by_count=False)
        self.assertEqual((grid.x.first, grid.x.last, grid.x.count), (.3, 0, 4))
        self.assertEqual((grid.y.first, grid.y.last, grid.y.remainder), (9, 9, 10))

    def test_invalid_grids(self):
        for value, diameter, by_count in [(0, 1, True), (1.5, 1, True), (-1, 1, False),
                                           (math.nan, 1, False), (2, 11, True), (2, 10, True)]:
            with self.subTest(value=value, diameter=diameter), self.assertRaises(ValueError):
                resolve_grid((0, 0), (10, 10), value, 1, diameter, by_count=by_count, outer_edges=True)


class ArrayTest(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.bumps = [
            VBump(1, 2, -1, 2, 3, 4, .5, 7), VBump(-1, 4, 3, -1, 4, -2, .2, 0),
            VBump(0, 0, 0, 0, 0, 1, 2, 7),
        ]
        self.source = self.folder / "source.vbump"
        to_hdf5(self.source, self.bumps, log_callback=quiet)
        self.logic.set_active_proxy(str(self.source))

    def test_selected_group_and_signed_steps(self):
        before = self.source.read_bytes()
        spec = ArraySpec(3, 2, -3, 8, group=7)
        stats = inspect_layout(self.source)
        self.assertEqual(stats.counts, {0: 1, 7: 2})
        self.assertEqual(spec.validate(stats), 13)
        expected = []
        for b in self.bumps:
            expected.extend([b + (x, y, 0) for y in (0, 8) for x in (0, -3, -6)] if b.group == 7 else [b])
        for size in (1, 2, 5, 65536):
            with self.subTest(size=size):
                dest = self.folder / f"array-{size}.h5"
                n = create_array(self.source, dest, spec, chunk_size=size)
                self.assertEqual(n, 13)
                self.assert_schema(dest, expected)
        self.assertEqual(self.source.read_bytes(), before)

    def test_new_group_per_source_per_position(self):
        # The source may have no cached bounds and non-contiguous group IDs.
        with h5py.File(self.source, "r+") as f:
            del f["groups"]
            del f["vbump"].attrs["bounding_box"]
        spec = ArraySpec(1, 3, 0, -5, new_groups=True)
        path, n = self.logic.array_proxy(spec)
        self.assertEqual(n, 9)
        expected = []
        for b in self.bumps:
            expected.append(b)
            for j in (1, 2):
                copy = b + (0, -5 * j, 0)
                copy.group = 8 + (j - 1) * 2 + (b.group == 7)
                expected.append(copy)
        self.assert_schema(path, expected)

    def test_zero_group_filter(self):
        path, _ = self.logic.array_proxy(ArraySpec(2, 1, 5, 0, 0, True))
        a, b, c = self.bumps
        moved = b + (5, 0, 0)
        moved.group = 8
        self.assert_schema(path, [a, b, moved, c])

    def test_invalid_arrays_do_not_write(self):
        specs = (ArraySpec(1, 1, 1, 1), ArraySpec(0, 2, 3, 1), ArraySpec(2, 2, 0, 1),
                 ArraySpec(2, 2, 1, math.inf), ArraySpec(2, 1, 1, 0, 88),
                 ArraySpec(2, 1, 1e-30, 0),
                 ArraySpec(2**31, 1, 1, 0, new_groups=True))
        for spec in specs:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                create_array(self.source, self.dest, spec)
            self.assertFalse(self.dest.exists())

    def test_cancellation_keeps_source_and_partial_exports_out(self):
        def cancel(_):
            raise CancelledError()

        before = self.source.read_bytes()
        with self.assertRaises(CancelledError):
            self.logic.array_proxy(ArraySpec(3, 4, 1, 2), self.logic.array_source(), cancel)
        with self.assertRaises(CancelledError):
            self.logic.grid_proxy(resolve_grid((0, 0), (2, 2), 2, 2, 1, by_count=True), 1, 0, 1, cancel)
        self.assertEqual(self.logic.proxy_h5_path, str(self.source))
        self.assertEqual(self.source.read_bytes(), before)
        dest = self.folder / "saved.csv"
        dest.write_bytes(b"previous")
        with self.assertRaises(CancelledError):
            self.logic.save_csv(dest, cancel)
        self.assertEqual(dest.read_bytes(), b"previous")
        self.assertEqual(set(self.folder.iterdir()), {self.source, dest})

    def test_csv_matches_existing_writer_without_full_materialization(self):
        path, _ = self.logic.array_proxy(ArraySpec(100, 60, .2, .4))
        self.logic.set_active_proxy(path)
        ref = self.folder / "export.csv"
        to_csv(ref, load_hdf5(path, log_callback=quiet), quiet)
        with patch.object(self.logic, "materialize_current", side_effect=AssertionError):
            self.logic.save_csv(self.dest)
        self.assertEqual(self.dest.read_bytes(), ref.read_bytes())

    def test_appended_grid_and_group_reassignment(self):
        grid = resolve_grid((3, 2), (4, 3), 1, 1, .1, by_count=True)
        path = self.logic.grid_proxy(grid, 3, 0, 1, quiet)
        combined = self.bumps + [VBump(3, 2, 0, 3, 2, 1, .1, 3)]
        self.assert_schema(path, combined)
        new_path = self.logic.copy_proxy_with_single_group(path, 9)
        for b in combined:
            b.group = 9
        self.assert_schema(new_path, combined)

    def test_import_csv_in_multiple_chunks(self):
        ref = self.folder / "source.csv"
        to_csv(ref, self.bumps * 22_000, quiet)
        path = self.logic.build_proxy_from_csv(str(ref))
        self.logic.set_active_proxy(path)
        self.assertEqual(self.logic.current_source_count(), 66_000)
        self.logic.save_csv(self.dest)
        # CSV inputs can contain integer notation, but proxy output is float64.
        expected = self.folder / "expected.csv"
        to_csv(expected, load_hdf5(path, log_callback=quiet), quiet)
        self.assertEqual(expected.read_bytes(), self.dest.read_bytes())
