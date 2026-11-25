"""macOS notification at the end of each run. Failures are ignored."""
from __future__ import annotations

import json
import subprocess


def notify(message: str, title: str = "stock-desk") -> None:
    script = f"display notification {json.dumps(message)} with title {json.dumps(title)}"
    try:
        subprocess.run(["osascript", "-e", script], check=False, timeout=10, capture_output=True)
    except Exception:
        pass
