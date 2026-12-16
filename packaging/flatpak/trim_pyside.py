"""Strip the PySide6-Essentials wheel down to what ScreenRec loads.

The wheel brings its own Qt (~245 MB): QML, Quick, Designer, tools and dozens
of plugins this app never touches. We keep the three binding modules the app
imports and the plugins a desktop window needs, then keep every Qt library
those still link to (read from each file's ELF NEEDED entries) and delete the
rest. Following the links, rather than listing files to delete, keeps this
right when a new Qt release adds or renames libraries.

    python3 trim_pyside.py /app/lib/python3.13/site-packages/PySide6

Fails (non-zero) when a kept file needs a Qt library the wheel doesn't have,
so a broken trim stops the build instead of shipping an app that won't start.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

BINDINGS = ("QtCore", "QtGui", "QtWidgets")

# Plugin folder -> file-name prefixes to keep ("" keeps the whole folder).
PLUGINS = {
    # offscreen: the build renders the launcher icons with no display.
    "platforms": ("libqwayland", "libqxcb", "libqoffscreen"),
    "platformthemes": ("libqxdgdesktopportal",),
    "platforminputcontexts": (
        "libcomposeplatforminputcontextplugin",
        "libibusplatforminputcontextplugin",
    ),
    "wayland-decoration-client": ("",),
    "wayland-graphics-integration-client": ("",),
    "wayland-shell-integration": ("",),
    "xcbglintegrations": ("",),
    # Not libqpdf: it needs QtPdf, which is in PySide6-Addons, not this wheel.
    "imageformats": ("libqgif", "libqico", "libqjpeg", "libqsvg"),
    "iconengines": ("",),
}

# Folders and files under PySide6/ that only matter for development.
DEV_ONLY = (
    "include",
    "lib",  # CMake files
    "doc",
    "typesystems",
    "glue",
    "scripts",
    "Qt/qml",
    "Qt/metatypes",
    "Qt/libexec",
    "Qt/translations",
)


def needed(path: Path) -> list[str]:
    """The sonames `path` links to, from `readelf -d`. Raises if readelf fails."""
    out = subprocess.run(
        ["readelf", "-d", str(path)], check=True, capture_output=True, text=True
    ).stdout
    return re.findall(r"\(NEEDED\)\s+Shared library: \[(.+?)\]", out)


def qt_closure(roots: dict[str, list[str]], libs: dict[str, list[str]]) -> set[str]:
    """Names in `libs` reachable from `roots` through NEEDED entries.

    `roots` and `libs` map a file to the sonames it needs. Sonames not in
    `libs` (glibc, X11, ...) come from the runtime and are ignored, except
    Qt's own: a missing libQt6* raises, since the app couldn't load.
    """
    keep: set[str] = set()
    todo = [name for deps in roots.values() for name in deps]
    while todo:
        name = todo.pop()
        if name in keep:
            continue
        if name not in libs:
            if name.startswith("libQt6"):
                raise FileNotFoundError(f"{name} is needed but not in the wheel")
            continue
        keep.add(name)
        todo.extend(libs[name])
    return keep


def kept_plugins(plugins: Path) -> list[Path]:
    keep = []
    for folder in sorted(p for p in plugins.iterdir() if p.is_dir()):
        prefixes = PLUGINS.get(folder.name)
        for file in sorted(folder.iterdir()):
            if prefixes is not None and file.name.startswith(prefixes):
                keep.append(file)
            else:
                file.unlink()
        if not any(folder.iterdir()):
            folder.rmdir()
    return keep


def trim(pyside: Path) -> None:
    for rel in DEV_ONLY:
        shutil.rmtree(pyside / rel, ignore_errors=True)
    for entry in list(pyside.iterdir()):
        name = entry.name
        unused_binding = name.endswith(".abi3.so") and name.split(".")[0] not in BINDINGS
        # Type stubs; and QML's helper library, which would pull in all of QML.
        dev_or_qml = name.endswith(".pyi") or name.startswith("libpyside6qml")
        # Qt's tools (designer, lupdate, qmlls, ...): the only files here without
        # an extension. Not told apart by the exec bit, which unzip may drop.
        is_tool = entry.is_file() and not entry.suffix
        if unused_binding or dev_or_qml or is_tool:
            entry.unlink()

    roots = [*sorted(pyside.glob("*.so*")), *kept_plugins(pyside / "Qt" / "plugins")]
    lib_dir = pyside / "Qt" / "lib"
    libs = {p.name: needed(p) for p in lib_dir.iterdir() if p.is_file()}
    keep = qt_closure({str(p): needed(p) for p in roots}, libs)
    for name in libs.keys() - keep:
        (lib_dir / name).unlink()


if __name__ == "__main__":
    trim(Path(sys.argv[1]))
