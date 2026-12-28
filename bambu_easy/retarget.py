"""Run Bambu Studio's command line to apply presets to a project."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .presets import PresetStore
from .studio import StudioInstall

OUTPUT_NAME = "retargeted.3mf"


class RetargetError(Exception):
    """Bambu Studio could not produce an output project."""


def apply_presets(studio: StudioInstall, store: PresetStore, source: str | os.PathLike,
                  workdir: str | os.PathLike, filaments: list[str],
                  machine: str | None = None, process: str | None = None,
                  timeout: float = 300.0) -> Path:
    """Export ``source`` with the given presets applied.

    Studio's rule is that values from ``--load-settings`` and ``--load-filaments`` beat
    the project's own, so a preset that is not loaded leaves the project's values alone.
    That is how a print on the same printer keeps the designer's process settings.
    """
    cmd = [str(studio.cli_path)]
    settings = [str(store.path("machine", machine))] if machine else []
    if process:
        settings.append(str(store.path("process", process)))
    if settings:
        cmd += ["--load-settings", ";".join(settings)]
    if filaments:
        cmd += ["--load-filaments", ";".join(str(store.path("filament", f)) for f in filaments)]
    cmd += ["--outputdir", str(workdir), "--export-3mf", OUTPUT_NAME, str(source)]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RetargetError(f"Bambu Studio timed out after {timeout:.0f}s") from None
    except OSError as exc:
        raise RetargetError(f"could not run Bambu Studio: {exc}") from exc

    out = Path(workdir) / OUTPUT_NAME
    if not out.is_file():
        tail = " | ".join((proc.stderr or proc.stdout or "").strip().splitlines()[-3:])
        raise RetargetError(f"Bambu Studio wrote no output (exit {proc.returncode}). {tail}")
    return out
