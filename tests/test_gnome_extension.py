"""Sanity checks for the GNOME Shell extension assets, schema, and installer."""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT_DIR = ROOT / "gnome-extension"


def test_gschema_minimal_and_shortcut_enabled_by_default() -> None:
    schema_xml = EXT_DIR / "schemas" / "org.gnome.shell.extensions.vox2ai.gschema.xml"
    tree = ET.parse(schema_xml)
    keys = {el.attrib["name"]: el for el in tree.findall(".//key")}
    assert set(keys.keys()) == {
        "shortcut-enabled",
        "activate-shortcut",
        "backend-port",
        "sound-feedback",
    }
    assert keys["shortcut-enabled"].findtext("default") == "true"
    assert (EXT_DIR / "schemas" / "gschemas.compiled").exists()


def test_no_deprecated_add_actor_in_extension() -> None:
    for js_file in EXT_DIR.rglob("*.js"):
        assert "add_actor" not in js_file.read_text(), f"Found add_actor in {js_file}"


def test_install_script_exists_and_executable() -> None:
    installer = ROOT / "install.sh"
    assert installer.exists()
    assert os.access(installer, os.X_OK)
