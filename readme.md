# Virtual Bump Generator

`py_bump_generator` is a PySide6 desktop tool for building, editing, importing, visualizing, and exporting virtual bump layouts. The current application entrypoint is [`main_ui.py`](/Users/stanchung/Downloads/py_bump_generator/py_bump_generator/main_ui.py:1), and the workflow is centered on a GUI backed by an HDF5 proxy workspace so it can handle larger bump sets without keeping every record in memory all the time.

## What It Does

The GUI supports these operations:

- Import bump data from `CSV`, `HDF5`, `VBUMP`, and `DXF`.
- Generate rectangular bump grids by `pitch` or by `count`.
- Edit bump `diameter` or `height`, optionally filtered by `group`.
- Move or duplicate bumps with optional new diameter and group reassignment.
- Delete a group.
- Preview the layout in an embedded 3D matplotlib view.
- Export to `CSV`, `HDF5`, `WDL` (weldline / airtrap), and `VTP`.

## Data Model

Each bump is represented as one vertical segment plus metadata:

```text
x0, y0, z0, x1, y1, z1, D, group
```

- `x0, y0, z0` and `x1, y1, z1` are the two endpoints of the bump axis.
- `D` is diameter.
- `group` is an integer group ID.
- The CSV header in the code states the unit is `mm`.

Example CSV format:

```csv
# Virtual Bump Configuration file. Unit:mm
# x0, y0, z0, x1, y1, z1, diameter, group
0,0,0,0,0,5,0.2,1
1,0,0,1,0,5,0.2,1
```

## Supported Formats

### Import

- `*.csv`
- `*.h5`
- `*.hdf5`
- `*.vbump`
- `*.dxf`

Notes:

- `*.vbump` is treated as HDF5 if `h5py` recognizes it as an HDF5 file.
- Non-DXF imports can optionally be reassigned to a single new group on load.
- Loading appends to the current workspace rather than replacing it.

### Export

- `CSV`
- `HDF5`
- `WDL` weldline
- `WDL` airtrap
- `VTP`

Notes:

- The save dialog offers `CSV` or `HDF5`.
- `WDL` and `VTP` are separate export actions in the GUI.

## GUI Workflow

Run from the package directory:

```bash
cd py_bump_generator
python main_ui.py
```

Main areas in the UI:

- `Workspace`: import data and save the current dataset.
- `Pattern Generation`: create a rectangular grid by pitch or by count.
- `Edit & Transform`: edit diameter, edit height, move/duplicate, delete group.
- `Export Meshes`: export weldline WDL, airtrap WDL, or VTP.
- `Plot Preview`: render a 3D preview and switch among top/front/side/isometric views.
- `Log Output`: shows progress and operation history.

The app starts in dark mode and can switch between dark and light themes.

## How Proxy Mode Works

The GUI does not operate directly on source files after import. Instead:

- Imported or generated data is converted into a proxy HDF5 file under `.proxy_runtime/`.
- Transformations create new proxy files and replace the active proxy.
- Bounding boxes are stored in the HDF5 dataset and per-group metadata so large datasets can be previewed without fully materializing every bump.

This is the main reason the tool can stay responsive with large layouts.

## Import Details

### CSV / HDF5 / VBUMP

- CSV is read as UTF-8 text.
- HDF5 data is expected to contain a dataset named `vbump`.
- The HDF5 writer stores a structured dataset with fields:

```text
x0, y0, z0, x1, y1, z1, D, group
```

- Bounding boxes are stored on the dataset as `bounding_box`.
- Per-group bounding boxes are stored under `groups/<group>/bounding_box`.

### DXF

DXF import is handled through [`VBump/DXFImport.py`](/Users/stanchung/Downloads/py_bump_generator/py_bump_generator/VBump/DXFImport.py:1).

Behavior:

- You choose which layers to import.
- You provide `group`, `height`, `base_z`, and `unit_scale`.
- The importer prefers real `CIRCLE` geometry when present.
- Closed polylines can also be converted by circle fitting when needed.
- The default unit scale is `0.001`.

Constraints:

- At least one layer must be selected.
- `height` must not be zero.
- `unit_scale` must not be zero.
- Polyline import depends on successful circle fitting and RMS tolerance checks.

## Pattern Generation

Two grid-generation modes are available:

- `Grid by Pitch`
- `Grid by Count`

Inputs include:

- start point `(x, y)`
- end point `(x, y)`
- diameter
- group
- base `z`
- height

Additional inputs:

- pitch mode uses `x_pitch` and `y_pitch`
- count mode uses `x_count` and `y_count`

Constraints from the implementation:

- Count values must be positive integers.
- Pitch values must be non-negative.
- A zero pitch is allowed and collapses generation to one row/column in that direction.

## Edit And Transform Rules

### Edit Diameter

- Sets a new diameter for all bumps or only one group.

### Edit Height

- Rescales each bump vector to the new height.
- Zero-length bumps are left unchanged.

### Move / Duplicate

- Uses a reference point and target point to compute translation.
- Can target all groups or a single group.
- Can duplicate instead of replace.
- Duplicate mode can assign a new diameter and/or new group.
- If you duplicate all groups and do not provide a new group, the tool auto-assigns fresh group IDs per original group.

### Delete Group

- Removes every bump whose `group` matches the chosen ID.

## Plotting Behavior

The plot view is backed by matplotlib and asks for a substrate box before rendering. The substrate dialog also supports auto-computing a box from current bump bounds.

Rendering mode depends on dataset size:

- `<= 10,000` source rows: full detailed bump rendering.
- `> 10,000`: bounding-box-oriented preview is used when possible.
- Very large datasets stay in reduced-detail mode using stored bounding-box markers instead of fully materializing all rows.

View shortcuts:

- Top `(XY)`
- Front `(XZ)`
- Side `(YZ)`
- Isometric

## Export Behavior

### CSV / HDF5

- HDF5 export copies the active proxy file.
- CSV export materializes the current proxy into full bump records first.

### WDL

Two WDL modes exist:

- `Weldline`
- `Airtrap`

Weldline export behavior:

- For datasets under `20,000` bumps, the tool exports every bump directly.
- For datasets at or above `20,000` bumps, it exports per-group AABB edges instead.

Airtrap export behavior:

- Exports the midpoint of each bump.

### VTP

- Exports each bump as one VTK PolyData line segment.
- Cell data includes `D` and `group`.

## Installation

Use Python `3.10+`.

```bash
cd py_bump_generator
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Dependencies in the current project include:

- `PySide6`
- `pyqtdarktheme`
- `matplotlib`
- `numpy`
- `h5py`
- `ezdxf`

If you cloned the repo without submodules, initialize them before using DXF features:

```bash
git submodule update --init --recursive
```

## Building A Standalone Executable

The packaging command documented in [`install.md`](/Users/stanchung/Downloads/py_bump_generator/py_bump_generator/install.md:1) is:

```bash
pyinstaller --noconsole --onefile --name "VBumpGenerator" --icon "icon.ico" --hidden-import="h5py._npystrings" --hidden-import="dxf_extract" --collect-all="ezdxf" main_ui.py
```

## Current Scope

This README reflects the code path in [`main_ui.py`](/Users/stanchung/Downloads/py_bump_generator/py_bump_generator/main_ui.py:1) and related GUI modules. Older documentation that mentions a separate CLI workflow is no longer accurate for the current tree.
