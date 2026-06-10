"""Rendering: Rich tables for humans, JSON for machines."""
from __future__ import annotations

import json
from typing import Any

from rich.console import Console
from rich.table import Table

console = Console()
_state = {"json": False}


def set_json_mode(enabled: bool) -> None:
    _state["json"] = enabled


def json_mode() -> bool:
    return _state["json"]


def print_items(items: list[dict], columns: list[tuple[str, str]], title: str | None = None) -> None:
    """Render a list of dicts. columns: (dict_key, header_label) pairs for table mode.

    JSON mode emits the full dicts (all keys), not just table columns.
    """
    if _state["json"]:
        console.print_json(json.dumps(items, default=str))
        return
    table = Table(title=title, header_style="bold cyan", show_lines=False)
    for _, label in columns:
        table.add_column(label, overflow="fold")
    for item in items:
        table.add_row(*[_cell(item.get(key)) for key, _ in columns])
    if not items:
        console.print(f"[dim]No results.[/dim]")
    else:
        console.print(table)


def print_detail(item: dict, body_key: str | None = None) -> None:
    """Render a single record as key/value lines, with an optional long-form body below."""
    if _state["json"]:
        console.print_json(json.dumps(item, default=str))
        return
    for key, value in item.items():
        if key == body_key:
            continue
        console.print(f"[bold cyan]{key}:[/bold cyan] {_cell(value)}")
    if body_key and item.get(body_key):
        console.print()
        console.print(item[body_key])


def print_result(data: dict | str) -> None:
    """Confirmation output for mutating commands."""
    if _state["json"]:
        if isinstance(data, str):
            data = {"status": "ok", "message": data}
        console.print_json(json.dumps(data, default=str))
        return
    if isinstance(data, dict):
        data = data.get("message") or json.dumps(data, default=str)
    console.print(f"[green]{data}[/green]")


def print_error(message: str) -> None:
    if _state["json"]:
        console.print_json(json.dumps({"status": "error", "message": message}))
    else:
        console.print(f"[red]Error:[/red] {message}")


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return str(value)
