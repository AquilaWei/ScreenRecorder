import importlib.util
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FLATPAK = ROOT / "packaging" / "flatpak"


def _install_metainfo():
    spec = importlib.util.spec_from_file_location(
        "install_metainfo", FLATPAK / "install_metainfo.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MANIFEST = FLATPAK / "io.github.AquilaWei.ScreenRecorder.yml"


def _trim_pyside():
    spec = importlib.util.spec_from_file_location("trim_pyside", FLATPAK / "trim_pyside.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_flatpak_wheels_are_the_versions_uv_lock_pins():
    # The manifest pins wheels by hand (Flatpak builds offline); a dependency
    # bump in uv.lock alone would leave the Flatpak on the old version - and
    # PySide6 on Linux on a different Qt than the Windows and macOS builds.
    shipped = dict(
        re.findall(
            r"/([a-z0-9_]+)-([0-9][^-]*)-[a-z0-9]+-[a-z0-9_]+-[a-z0-9_]+\.whl", MANIFEST.read_text()
        )
    )
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    locked = {p["name"].replace("-", "_"): p["version"] for p in lock["package"]}
    names = ("jeepney", "platformdirs", "tomli_w", "pyside6_essentials", "shiboken6")
    assert shipped == {name: locked[name] for name in names}


def test_flatpak_does_not_take_pyside_from_the_base_app():
    # The base app's PySide6 is built on the runtime's Qt private API and
    # stops loading at the runtime's next Qt patch release (0.3.0 broke so).
    assert "io.qt.PySide.BaseApp" not in MANIFEST.read_text()


def test_flatpak_does_not_let_qt_load_the_runtimes_plugins():
    assert "- --unset-env=QT_PLUGIN_PATH" in MANIFEST.read_text()


def test_trim_keeps_qt_libraries_needed_through_other_qt_libraries():
    roots = {"QtWidgets.abi3.so": ["libQt6Widgets.so.6", "libc.so.6"]}
    libs = {
        "libQt6Widgets.so.6": ["libQt6Gui.so.6"],
        "libQt6Gui.so.6": ["libQt6Core.so.6"],
        "libQt6Core.so.6": [],
        "libQt6Quick.so.6": ["libQt6Gui.so.6"],
    }
    assert _trim_pyside().qt_closure(roots, libs) == {
        "libQt6Widgets.so.6",
        "libQt6Gui.so.6",
        "libQt6Core.so.6",
    }


def test_trim_fails_when_a_kept_file_needs_a_qt_library_the_wheel_lacks():
    roots = {"libqpdf.so": ["libQt6Pdf.so.6"]}
    with pytest.raises(FileNotFoundError, match="libQt6Pdf.so.6"):
        _trim_pyside().qt_closure(roots, {})


def test_release_date_comes_from_the_versions_changelog_heading():
    changelog = "# Changelog\n\n## Unreleased\n\n## 0.1.1 - 2026-09-24\n\n## 0.1.0 - 2026-09-20\n"
    assert _install_metainfo().release_date(changelog, "0.1.1") == "2026-09-24"


def test_release_date_does_not_match_a_longer_version_with_the_same_prefix():
    changelog = "## 0.1.10 - 2026-12-01\n\n## 0.1.1 - 2026-09-24\n"
    assert _install_metainfo().release_date(changelog, "0.1.1") == "2026-09-24"
