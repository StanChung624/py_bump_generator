# Virtual Bump Generator

`py_bump_generator` is a PySide6 desktop tool for building, editing, importing, visualizing, and exporting virtual bump layouts. The current application entrypoint is [`main_ui.py`](main_ui.py), and the workspace keeps grid and array parameters in memory and imported data in temporary HDF5 files.

## What It Does

The GUI supports these operations:

- Import bump data from `CSV`, `HDF5`, `VBUMP`, and `DXF`.
- Generate a grid by pitch or count, using either bump centers or outer edges.
- Repeat an existing layout or one group as a rectangular XY array.
- Edit bump `diameter` or `height`, optionally filtered by `group`.
- Move or duplicate bumps with optional new diameter and group reassignment.
- Delete a group.
- Inspect a live XY preview or open the embedded 3D view.
- Save as `CSV` or `HDF5`, or export a `VTP` file for viewing in [ParaView](https://www.paraview.org/download/).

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

| Format | GUI support |
| --- | --- |
| CSV and HDF5 | Save Data |
| VTP | Export VTP |
| WDL Weldline and Airtrap | Unsupported. Both actions are disabled. |

## GUI Workflow

Run from the package directory:

```bash
cd py_bump_generator
python main_ui.py
```

Main areas in the UI:

- `Workspace`: import data and save the current dataset.
- `Pattern Generation` creates grids by pitch or count and arrays of existing bumps.
- `Edit & Transform`: edit diameter, edit height, move/duplicate, delete group.
- `Export` provides VTP export and a link to the free ParaView download.
- `XY Preview` updates automatically. Select `Render 3D Plot` to switch among top, front, side and isometric views.
- `Log Output` shows progress and operation history. Collapse it to enlarge the preview.

The app starts in dark mode. Choose **繁中** or **EN** in the main window to change the interface immediately. The selection persists on this computer. Existing log entries retain their original language. Switching languages leaves the workspace, plot orientation, units, file headers and group IDs intact.

### 快速操作

主畫面左側提供匯入、建立、編輯與匯出，右側自動顯示 XY 預覽。上方列出顆數、群組數和實際外框。按「繪製 3D 圖」設定基板，按「XY 預覽」返回平面圖。按「操作紀錄」可收合紀錄區。

1. 在主視窗選「繁中」。選「依間距建立格點」或「依數量建立格點」，再指定起終點代表「凸塊中心」或「版圖外框」。
2. 確認右側預覽的首末中心、實際外框與剩餘距離。若指定外框為 X = 0 到 100 mm、直徑 10 mm、間距 20 mm，中心會落在 5、25、45、65、85 mm，右側剩餘 10 mm。
3. 建立格點或匯入資料後，選「矩形陣列」。指定全部群組或單一群組，設定欄數、列數與間距。3 欄 × 2 列包含原件，會多出 5 份。負間距會反向排列。
4. 「為每份副本分配新的群組編號」可讓各份版圖在大型 3D 圖中分別顯示外框。未勾選時，副本沿用原群組。
5. 核對總數，按「建立陣列」，再按「儲存資料」選擇 HDF5 或 CSV。
6. 如需在外部檢視，按「匯出 VTP」。可從[官網免費下載 ParaView](https://www.paraview.org/download/)，選擇 File → Open，開啟 `.vtp` 檔並按 Apply。每條線段代表一顆凸塊的軸線。可依 `group` 或 `D` 著色。
7. 縫合線和包封兩種 WDL 匯出均不支援。

## How the Workspace Works

Imported files are copied or converted into private HDF5 sources in a temporary folder for the current session. Save before quitting. A grid stores its coordinates, counts and physical parameters. An array stores its translation rule. Appends and edits are applied in order when rows are requested. Normal edits do not rewrite the workspace.

Counts and outer bounds are updated per group. Changing the height of inclined or mixed-height bumps requires a streaming pass over the affected layout for exact bounds. Additional group IDs consume memory proportional to the number of groups. The full row set is generated in batches for export, and a small plot can request detailed rows. Cancelling a file export discards its temporary output and leaves the existing destination intact.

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

DXF import is handled through [`VBump/DXFImport.py`](VBump/DXFImport.py).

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

### Grid by Pitch / Grid by Count

Coordinates are in millimeters. Choose what **Start** and **End** mean before creating the grid.

| Reference | First position | End constraint |
| --- | --- | --- |
| Bump centers (default) | Center at Start | The last center can reach End. The physical edge extends another radius. |
| Outer edges | Center one radius inside Start on each axis | Every bump must fit inside the box. Each axis must span at least one diameter. |

Both modes follow the direction from Start toward End, including decreasing coordinates. The dashed box represents the input coordinates. The two center positions, actual outer bounds and unused distances are computed from the same layout used by the writer. Large previews sample positions and keep the endpoints.

- **Count** uses the requested positive integer count directly. With two or more positions, centers span the full available interval. An axis with a count of one uses its first center. An interval with no available travel only allows one position.
- **Pitch** uses non-negative center-to-center spacing. A pitch of zero places one position on that axis. A partial last step is omitted. The preview reports unused space without stretching the pitch.
- Choose a positive diameter, group ID, base Z and height. The dialog warns if neighboring bumps overlap.

### Rectangular Array

Import data or create a grid first. Select **All groups** or one source group. Columns (X) and rows (Y) include the original at offset (0, 0). The preview shows the bounding box of the selected layout at each position. The initial pitch is the width and height of that box, including radii. Change it to set the desired translation between corresponding points. Negative pitch reverses an axis. Repeated axes require nonzero pitch.

For column `i` and row `j` starting at zero, both endpoints move by `(i * x_pitch, j * y_pitch, 0)`. Each selected source record stays in place and is followed by its copies, X varying fastest. Unselected records appear once. Diameter, Z coordinates and tilt are preserved.

By default copies retain their source group IDs. **New group IDs for each copy** assigns one fresh ID for every source group at each new position, starting above the highest existing ID. The preview warns about overlapping layout boxes. It does not perform a bump-by-bump collision test.

For a workspace of 300 bumps with 80 in the selected group, a 3 × 2 array adds 400 bumps and produces 700 total. The workspace adopts the new layout only after the operation succeeds. Cancelling a running array or grid leaves the original workspace active.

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

The automatic XY view draws bump footprints for up to 10,000 bumps. Larger layouts show physical group bounds. The preview can stay in this mode after a large deletion to avoid replaying the full source. Above 2,000 groups, XY shows the overall bounds only. The preview title indicates the level of detail. Colors follow sorted group IDs and repeat every ten groups.

The 3D view uses matplotlib and asks for a substrate box before rendering. The substrate dialog also supports auto-computing a box from current bump bounds.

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

- A pristine HDF5 import is copied with its metadata intact. A generated or edited layout is streamed to the existing `vbump` dataset and `groups` structure with gzip level 1. The writer computes the final bounding boxes from the rows it writes.
- CSV import and export use bounded batches. The header, field order and numeric representation are unchanged.

### VTP and ParaView

1. Select **Export VTP** and save the `.vtp` file.
2. [Download ParaView for free](https://www.paraview.org/download/) if needed. The download button opens the official website in your browser.
3. In ParaView, select **File → Open**, choose the file, and click **Apply**. See the [ParaView data loading guide](https://docs.paraview.org/en/latest/UsersGuide/dataIngestion.html).
4. Each bump is one VTK PolyData line. Its diameter `D` and `group` are cell data. Use those arrays for coloring.

The writer keeps the original inline binary representation. Points are written in batches, while large diameter and group arrays spill to temporary disk storage. Allow room for the file and the temporary arrays. The existing 32-bit byte count limits a single VTP to 178,956,970 bumps. For larger layouts use HDF5 or CSV.

### Unsupported exports

WDL Weldline and WDL Airtrap are disabled in both interface languages.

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

The packaging command documented in [`install.md`](install.md) is:

```bash
pyinstaller --noconsole --onefile --name "VBumpGenerator" --icon "icon.ico" --hidden-import="h5py._npystrings" --hidden-import="dxf_extract" --collect-all="ezdxf" main_ui.py
```

## Tests

Run `python -m unittest discover -s tests -v` in the project environment. The UI tests use the Qt offscreen platform and isolated settings. Coverage includes positioning, bounds, group handling, cancellation, switching languages, grid and array creation, 3D rendering and file compatibility.

## Current Scope

This README reflects the code path in [`main_ui.py`](main_ui.py) and related GUI modules. Older documentation that mentions a separate CLI workflow is no longer accurate for the current tree.
