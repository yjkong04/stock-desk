"""Point-in-time record of exactly what the job fetched each night (for honest backtests later)."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path


def save(raw_dir: Path, day: date, name: str, payload) -> Path:
    folder = Path(raw_dir) / day.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.json"
    path.write_text(json.dumps(payload, indent=2, default=str))
    return path


def latest(raw_dir: Path, name: str) -> tuple[date, object] | None:
    raw_dir = Path(raw_dir)
    if not raw_dir.is_dir():
        return None
    for folder in sorted((p for p in raw_dir.iterdir() if p.is_dir()), reverse=True):
        path = folder / f"{name}.json"
        if path.exists():
            return date.fromisoformat(folder.name), json.loads(path.read_text())
    return None
