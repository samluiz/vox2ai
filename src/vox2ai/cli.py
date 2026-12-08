"""Minimal CLI for vox2ai."""

from __future__ import annotations

import json

import click

from vox2ai.audio_input import list_input_devices
from vox2ai.config import config_path, ensure_config, load_config
from vox2ai.doctor import run_doctor


@click.group(invoke_without_command=True)
@click.pass_context
def cli(ctx: click.Context) -> None:
    """vox2ai — simple GNOME-native voice & text PC agent.

    Running `vox2ai` with no subcommand starts the local WebSocket backend.
    """
    if ctx.invoked_subcommand is None:
        from vox2ai.desktop_server import run_server

        run_server()


@cli.command()
@click.option("--host", default=None, help="Bind address (default: 127.0.0.1)")
@click.option("--port", type=int, default=None, help="Port number (default: 8765)")
def server(host: str | None, port: int | None) -> None:
    """Start the local WebSocket backend for the GNOME Shell extension."""
    from vox2ai.desktop_server import run_server

    run_server(host=host, port=port)


@cli.command()
@click.option("--force", is_flag=True, help="Overwrite existing config.toml.")
def init(force: bool) -> None:
    """Write a minimal default config.toml (optional — zero-config works out of the box)."""
    path = ensure_config(force=force)
    click.echo(f"Config written to {path}")


@cli.command()
def doctor() -> None:
    """Check provider, microphone, screen capture, and desktop dependencies."""
    run_doctor()


@cli.command(name="config-path")
def config_path_cmd() -> None:
    """Print the resolved config.toml path."""
    click.echo(config_path())


@cli.command(name="audio-devices")
@click.option("--json", "as_json", is_flag=True, help="Print JSON output.")
def audio_devices(as_json: bool) -> None:
    """List available microphone input devices."""
    cfg = load_config(auto_detect=False)
    devices = list_input_devices()
    if as_json:
        click.echo(json.dumps({"selected": cfg.voice.input_device, "devices": devices}))
        return
    click.echo(f"Selected: {cfg.voice.input_device or 'auto'}")
    for dev in devices:
        marker = "*" if dev["id"] == cfg.voice.input_device else " "
        click.echo(f"{marker} {dev['id']}\t{dev['label']}")
