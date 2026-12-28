"""Locate Bambu Studio and its data folders on macOS, Windows and Linux."""
from __future__ import annotations

import glob
import os
import platform
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

ENV_CLI = "BAMBU_STUDIO_CLI"
ENV_DATA_DIR = "BAMBU_STUDIO_DATA_DIR"

_VERSION_RE = re.compile(r"BambuStudio-(\d+(?:\.\d+)+)")


class StudioNotFoundError(Exception):
    """Bambu Studio could not be located or has never been run."""


@dataclass(frozen=True)
class StudioInstall:
    cli_path: Path
    data_dir: Path | None
    version: str | None = None

    @property
    def system_root(self) -> Path | None:
        """Folder holding Bambu's own machine/process/filament presets."""
        if self.data_dir is None:
            return None
        root = self.data_dir / "system" / "BBL"
        return root if root.is_dir() else None

    @property
    def user_root(self) -> Path | None:
        """Folder holding per-account user presets (user/<id>/...)."""
        if self.data_dir is None:
            return None
        root = self.data_dir / "user"
        return root if root.is_dir() else None


def _cli_candidates() -> list[Path]:
    system = platform.system()
    found: list[Path] = []
    if system == "Darwin":
        for base in (Path("/Applications"), Path.home() / "Applications"):
            found.append(base / "BambuStudio.app/Contents/MacOS/BambuStudio")
    elif system == "Windows":
        for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(var)
            if base:
                found.append(Path(base) / "Bambu Studio" / "bambu-studio.exe")
                found.append(Path(base) / "Programs" / "Bambu Studio" / "bambu-studio.exe")
    else:
        which = shutil.which("bambu-studio")
        if which:
            found.append(Path(which))
        found.append(Path("/opt/BambuStudio/bin/bambu-studio"))
        found.append(Path("/usr/bin/bambu-studio"))
        for pattern in ("~/Applications/*ambu*tudio*.AppImage", "~/*ambu*tudio*.AppImage"):
            found.extend(Path(p) for p in sorted(glob.glob(os.path.expanduser(pattern))))
    return found


def _data_dir_candidates() -> list[Path]:
    system = platform.system()
    if system == "Darwin":
        return [Path.home() / "Library/Application Support/BambuStudio"]
    if system == "Windows":
        appdata = os.environ.get("APPDATA")
        return [Path(appdata) / "BambuStudio"] if appdata else []
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return [
        base / "BambuStudio",
        Path.home() / ".var/app/com.bambulab.BambuStudio/config/BambuStudio",
    ]


def read_version(cli_path: Path) -> str | None:
    """Ask the CLI for its version. The first line of --help is 'BambuStudio-<version>:'."""
    try:
        # Studio writes a result.json into its working directory even for --help.
        with tempfile.TemporaryDirectory(prefix="bambu_easy_version_") as scratch:
            proc = subprocess.run(
                [str(cli_path), "--help"], capture_output=True, text=True, timeout=30, cwd=scratch
            )
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = _VERSION_RE.search(proc.stdout or proc.stderr or "")
    return match.group(1) if match else None


def find_studio(cli_path: str | os.PathLike | None = None,
                data_dir: str | os.PathLike | None = None,
                with_version: bool = True) -> StudioInstall:
    """Locate Bambu Studio. Explicit args beat env vars beat auto-detection.

    Raises StudioNotFoundError when no CLI executable exists.
    """
    explicit = cli_path or os.environ.get(ENV_CLI)
    if explicit:
        candidates = [Path(explicit).expanduser()]
    else:
        candidates = _cli_candidates()
    cli = next((c for c in candidates if c.is_file()), None)
    if cli is None:
        tried = ", ".join(str(c) for c in candidates) or "(no known locations on this OS)"
        raise StudioNotFoundError(
            "Bambu Studio was not found. Install it from "
            "https://bambulab.com/en/download/studio or set "
            f"{ENV_CLI} to the executable. Looked in: {tried}"
        )

    env_data = data_dir or os.environ.get(ENV_DATA_DIR)
    if env_data:
        data = Path(env_data).expanduser()
    else:
        data = next((d for d in _data_dir_candidates() if d.is_dir()), None)

    version = read_version(cli) if with_version else None
    return StudioInstall(cli_path=cli, data_dir=data, version=version)
