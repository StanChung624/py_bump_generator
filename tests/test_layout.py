import base64
from concurrent.futures import CancelledError
from pathlib import Path
import struct
import tempfile
import unittest
from xml.etree import ElementTree
from unittest.mock import patch

import h5py
import numpy as np

from VBump.Array import ArraySpec
from VBump.Basic import VBump, load_csv, load_hdf5, to_hdf5
from VBump.CreateRectangularArea import resolve_grid
from VBump.ExportVTP import MAX_VTP_ROWS, write_vtp_blocks
from VBump.Layout import Edit, Layout
from ui.logic import VBumpLogic


def quiet(_):
    pass


def grid(nx=3, ny=2, gid=4):
    return Layout.grid(resolve_grid((0, 0), (nx - 1, ny - 1), nx, ny, .5, by_count=True), gid, 1, -2)


class LayoutTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.logic = VBumpLogic(self.folder, quiet)

    def verify_h5(self, plan):
        self.logic.activate(plan)
        path = self.folder / "result.vbump"
        self.logic.save_hdf5(path)
        loaded = load_hdf5(path, log_callback=quiet)
        self.assertEqual(len(loaded), plan.stats.total)
        self.assertEqual(loaded, self.logic.materialize_current())
        self.assertEqual(loaded.group_bounding_boxes.keys(), plan.stats.boxes.keys())
        for group, box in loaded.group_bounding_boxes.items():
            np.testing.assert_allclose(box, plan.stats.boxes[group], atol=1e-12)
        if loaded:
            np.testing.assert_allclose(loaded.bounding_box, plan.stats.bounds, atol=1e-12)
        return loaded

    def test_hundred_million_uniform_edits_without_reading_rows(self):
        with patch("VBump.Layout.grid_blocks", side_effect=AssertionError):
            plan = grid(1000, 1000).array(ArraySpec(10, 10, -1000, 1000))
            plan = plan.edit(Edit(diameter=.2)).edit(Edit(height=3))
            plan = plan.edit(Edit(delta=(1, 2, -1))).edit(Edit(group=4, new_group=10))
            self.logic.activate(plan)
            self.assertEqual(self.logic.current_source_count(), 100_000_000)
            self.assertEqual(len(self.logic.current_vbumps), 2)
            self.assertEqual(plan.stats.counts, {10: 100_000_000})
            np.testing.assert_allclose(plan.stats.bounds, [[-8999.1, 1.9, -3], [1000.1, 10001.1, 0]])
            self.assertFalse(list(self.folder.iterdir()))

    def test_edit_array_append_export_replay(self):
        plan = grid().array(ArraySpec(3, 2, -4, 7, new_groups=True))
        plan = plan.edit(Edit(group=5, diameter=2, delta=(1, 2, 3)))
        plan = plan.edit(Edit(group=6, delete=True))
        plan = plan.edit(Edit(group=7, duplicate=True, new_group=5))
        plan = plan.append(grid(2, 2, 12)).array(ArraySpec(1, 2, 0, 75, group=5))
        self.assertEqual(plan.stats.counts, {4: 6, 5: 24, 7: 6, 8: 6, 9: 6, 12: 4})
        self.assertFalse(list(self.folder.iterdir()))
        loaded = self.verify_h5(plan)
        csv = self.folder / "result.csv"
        self.logic.save_csv(csv)
        self.assertEqual(load_csv(csv, quiet), loaded)
        self.assertEqual(self.verify_h5(plan), loaded)
        self.assertEqual(loaded[1], VBump(-3, 2, 4, -3, 2, 2, 2, 5))
        self.assertEqual(loaded[2], VBump(-3, 77, 4, -3, 77, 2, 2, 5))

    def test_mixed_or_tilted_height_and_legacy_metadata(self):
        source = self.folder / "source.h5"
        to_hdf5(source, [VBump(0, 0, 1, 3, 4, 1, 1, 9), VBump(2, 2, 2, 2, 2, 2, .1, 3)], log_callback=quiet)
        with h5py.File(source, "a") as f:
            f.attrs["custom"] = 1
        self.logic.set_active_proxy(str(source))
        original = source.read_bytes()
        self.logic.save_hdf5(self.folder / "saved.h5")
        self.assertEqual(original, (self.folder / "saved.h5").read_bytes())
        plan = self.logic.layout.array(ArraySpec(2, 1, 1, 0))
        plan = plan.edit(Edit(height=10)).edit(Edit(duplicate=True, delta=(2, 0, 0)))
        rows = self.verify_h5(plan)
        self.assertEqual(rows[0], VBump(0, 0, 1, 6, 8, 1, 1, 9))
        self.assertEqual(rows[1], VBump(2, 0, 1, 8, 8, 1, 1, 10))
        self.assertEqual(rows[5].group, 11)
        self.assertEqual(source.read_bytes(), original)
        with self.assertRaises(ValueError):
            self.logic.save_csv(source)

    def test_cancelled_exports_keep_existing_files(self):
        self.logic.activate(grid().array(ArraySpec(500, 100, 4, 3)))
        path = self.folder / "keep"
        path.write_bytes(b"original")
        def cancel(_):
            raise CancelledError()
        for save in (self.logic.save_vtp, self.logic.save_hdf5, self.logic.save_csv):
            with self.assertRaises(CancelledError):
                save(path, cancel)
            self.assertEqual(path.read_bytes(), b"original")
            self.assertEqual(list(self.folder.iterdir()), [path])

    def test_vtp_binary_headers_and_payload_across_chunks(self):
        plan = grid(1, 1).array(ArraySpec(65539, 1, 2, 0))
        self.logic.activate(plan)
        file = self.folder / "multi.vtp"
        self.logic.save_vtp(file)
        root = ElementTree.parse(file)
        data = {}
        for element in root.iter("DataArray"):
            payload = base64.b64decode(element.text.strip(), validate=True)
            self.assertEqual(struct.unpack("<I", payload[:4])[0], len(payload) - 4)
            kind = "<f4" if element.get("type") == "Float32" else "<i4"
            data[element.get("Name", "points")] = np.frombuffer(payload, dtype=kind, offset=4)
        self.assertEqual(len(data["points"]), 6 * plan.stats.total)
        np.testing.assert_array_equal(data["points"][-6:], [131076, 0, 1, 131076, 0, -1])
        np.testing.assert_array_equal(data["connectivity"], np.arange(2 * plan.stats.total))
        np.testing.assert_array_equal(data["offsets"], np.arange(2, 2 * plan.stats.total + 1, 2))
        np.testing.assert_array_equal(data["group"], 4)
        np.testing.assert_array_equal(data["D"], .5)
        with self.assertRaises(ValueError):
            write_vtp_blocks([], MAX_VTP_ROWS + 1, file)

    def test_delete_all_and_reuse(self):
        empty = grid().edit(Edit(4, delete=True))
        self.assertEqual(self.verify_h5(empty), [])
        self.assertEqual(len(self.verify_h5(empty.append(grid()))), 6)
