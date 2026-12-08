"""Minimal local environment check for `vox2ai doctor`."""

from __future__ import annotations

import shutil
import sys

import click

from vox2ai.audio_input import list_input_devices
from vox2ai.config import config_path, load_config
from vox2ai.providers import is_provider_configured, resolve_base_url, resolve_model
from vox2ai.screen_context import ocr_available, screen_capture_available


def run_doctor() -> None:
    """Print a concise health check of the local vox2ai setup."""
    cfg_file = config_path()
    cfg = load_config(auto_detect=True, probe_local=True)

    checks: list[tuple[str, bool, str]] = [
        ("Python", sys.version_info >= (3, 11), sys.version.split()[0]),
        (
            "Config",
            True,
            f"{cfg_file} ({'exists' if cfg_file.exists() else 'using zero-config defaults'})",
        ),
        (
            "AI Provider",
            is_provider_configured(cfg.llm),
            f"{cfg.llm.provider} / {resolve_model(cfg.llm)} ({resolve_base_url(cfg.llm)})",
        ),
    ]

    try:
        devices = list_input_devices()
        checks.append(("Microphone", bool(devices), f"{len(devices)} input device(s) detected"))
    except Exception as exc:
        checks.append(("Microphone", False, str(exc)))

    checks.append(
        (
            "Screen capture",
            screen_capture_available(),
            "available" if screen_capture_available() else "portal / gnome-screenshot missing",
        )
    )
    checks.append(
        (
            "OCR fallback",
            ocr_available(),
            "tesseract available" if ocr_available() else "optional (sudo dnf install tesseract)",
        )
    )
    checks.append(
        (
            "Clipboard",
            bool(shutil.which("wl-copy") or shutil.which("xclip")),
            "wl-clipboard/xclip available"
            if (shutil.which("wl-copy") or shutil.which("xclip"))
            else "optional (install wl-clipboard)",
        )
    )

    for name, ok, detail in checks:
        tag = "OK" if ok else "!!"
        click.echo(f"[{tag}] {name}: {detail}")
