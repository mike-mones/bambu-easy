"""Run Bambu Studio's command line to apply presets to a project."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from .presets import PresetStore
from .studio import StudioInstall

OUTPUT_NAME = "retargeted.3mf"
# Template keys Studio pulls in through ``include``. A retargeted project missing them would
# have no real start sequence and no AMS filament changes, even though it still slices.
GCODE_TEMPLATE_KEYS = ("machine_start_gcode", "machine_end_gcode", "change_filament_gcode",
                       "layer_change_gcode", "time_lapse_gcode")


class RetargetError(Exception):
    """Bambu Studio could not produce an output project."""


def write_flattened(store: PresetStore, kind: str, name: str, folder: Path, filename: str) -> Path:
    """Write a preset with its ``inherits`` and ``include`` chain already applied.

    Studio's command line reads only the keys written in the file it is given. A Bambu
    system preset keeps most of its values, including each printer's bed and G-code, in
    the parents and templates it names, so those would otherwise be lost.
    """
    data = store.resolve(kind, name)
    data.pop("include", None)
    data.pop("inherits", None)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    path.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")
    return path


def _export(studio: StudioInstall, source: Path, out_dir: Path, settings: list[str], filaments: list[str],
            timeout: float) -> Path:
    cmd = [str(studio.cli_path)]
    if settings:
        cmd += ["--load-settings", ";".join(settings)]
    if filaments:
        cmd += ["--load-filaments", ";".join(filaments)]
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd += ["--outputdir", str(out_dir), "--export-3mf", OUTPUT_NAME, str(source)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RetargetError(f"Bambu Studio timed out after {timeout:.0f}s") from None
    except OSError as exc:
        raise RetargetError(f"could not run Bambu Studio: {exc}") from exc
    out = out_dir / OUTPUT_NAME
    if not out.is_file():
        tail = " | ".join((proc.stderr or proc.stdout or "").strip().splitlines()[-3:])
        raise RetargetError(f"Bambu Studio wrote no output (exit {proc.returncode}). {tail}")
    return out


def apply_presets(studio: StudioInstall, store: PresetStore, source: str | os.PathLike,
                  workdir: str | os.PathLike, filaments: list[str],
                  machine: str | None = None, process: str | None = None,
                  timeout: float = 300.0) -> Path:
    """Export ``source`` with the given presets applied.

    Studio's rule is that values from ``--load-settings`` and ``--load-filaments`` beat
    the project's own, so a preset that is not loaded leaves the project's values alone.
    That is how a print on the same printer keeps the designer's process settings.

    Studio's command line does not move objects to suit a new bed here, because a
    process for the new printer is always loaded with it. Its own printer-switch path
    reads presets from a ``process_full`` folder that the desktop app does not ship.
    The caller moves the plates with :func:`bambu_easy.plate.fit_plates_to_bed`.
    """
    work = Path(workdir)
    folder = work / "presets"
    settings = []
    if machine:
        settings.append(str(write_flattened(store, "machine", machine, folder, "machine.json")))
    if process:
        settings.append(str(write_flattened(store, "process", process, folder, "process.json")))
    paths = [str(write_flattened(store, "filament", f, folder, f"filament_{i + 1}.json"))
             for i, f in enumerate(filaments)]
    return _export(studio, Path(source).resolve(), work, settings, paths, timeout)
