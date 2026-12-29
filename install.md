# Build the desktop application

First, ensure submodules are initialized and requirements are installed:
``` terminal
git submodule update --init --recursive
python -m pip install -r requirements.txt ./external/dxfextractor "pyinstaller>=6.12,<7"
```

For Windows x64, run PyInstaller in the project root.
``` terminal
pyinstaller --noconsole  --onefile --name "VBumpGenerator" --icon "icon.ico" --hidden-import="h5py._npystrings" --hidden-import="dxf_extract" --collect-all="ezdxf" main_ui.py
```

On macOS, build on the target architecture. The default local signature is ad hoc.

```bash
python -m PyInstaller --windowed --onedir --name VBumpGenerator \
  --osx-bundle-identifier com.stanchung.vbumpgenerator --icon "$PWD/icon.ico" \
  --hidden-import=h5py._npystrings --hidden-import=dxf_extract \
  --collect-all ezdxf main_ui.py
codesign --verify --deep --strict dist/VBumpGenerator.app
```

Copy `dist/VBumpGenerator.app` to Applications. Each launch uses its own temporary workspace outside the application bundle.
