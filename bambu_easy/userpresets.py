"""Generate Bambu Studio user filament presets from the overrides in the user's config.

Studio's GUI re-reads a project's filament from its preset *name*. A preset that
carries the user's own values (for example a 230 C nozzle temperature) is the
reliable way to have those values show up in the GUI, so for each override we
write a small user preset that ``inherits`` Bambu's system preset and changes
only the overridden keys. The files are generated from the user's own Studio
install and config. Nothing from Bambu's presets is copied or shipped here.
"""
from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config
from .overlay import fit_shape
from .presets import PresetNotFoundError, PresetStore
from .studio import StudioInstall

SUFFIX = " bambu-easy"


def override_preset_name(system_name: str) -> str:
    return f"{system_name}{SUFFIX}"


def active_user_dir(studio: StudioInstall) -> Path | None:
    """The Studio account folder whose presets the GUI is using."""
    root = studio.user_root
    if root is None:
        return None
    conf = studio.data_dir / "BambuStudio.conf" if studio.data_dir else None
    if conf and conf.is_file():
        try:
            folder = json.loads(conf.read_text(encoding="utf-8")).get("app", {}).get("preset_folder")
        except (OSError, ValueError):
            folder = None
        if folder and (root / str(folder)).is_dir():
            return root / str(folder)
    folders = [p for p in root.iterdir() if p.is_dir()]
    return max(folders, key=lambda p: p.stat().st_mtime) if folders else None


def installed_override_presets(studio: StudioInstall) -> set[str]:
    user = active_user_dir(studio)
    if user is None or not (user / "filament").is_dir():
        return set()
    return {p.stem for p in (user / "filament").glob(f"*{SUFFIX}.json")}


@dataclass
class InstallReport:
    target: Path | None = None
    installed: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def install_override_presets(studio: StudioInstall, store: PresetStore, config: Config,
                             model: str, overwrite: bool = False) -> InstallReport:
    report = InstallReport()
    user = active_user_dir(studio)
    if user is None:
        report.warnings.append("No Bambu Studio user folder found. Open Bambu Studio once, then try again.")
        return report
    target = user / "filament"
    target.mkdir(parents=True, exist_ok=True)
    report.target = target

    systems: dict[str, dict] = {}
    for selector, overrides in config.filament_overrides.items():
        if selector.strip() == "*":
            continue
        for machine in (m for m in store.machines() if m.model.lower() == model.lower()):
            try:
                preset = store.select_filament(machine, query=selector, exact=True)
            except PresetNotFoundError:
                continue
            systems.setdefault(preset, {}).update(overrides)
    if not systems:
        report.warnings.append("No filament override in the config matches a Bambu filament preset by name.")

    for system_name, overrides in sorted(systems.items()):
        name = override_preset_name(system_name)
        json_path = target / f"{name}.json"
        if json_path.exists() and not overwrite:
            report.unchanged.append(name)
            continue
        resolved = store.resolve("filament", system_name)
        body: dict = {"type": "filament", "name": name, "inherits": system_name, "from": "User",
                      "instantiation": "true"}
        if resolved.get("compatible_printers") is not None:
            body["compatible_printers"] = resolved["compatible_printers"]
        for key, value in overrides.items():
            if key in resolved:
                body[key] = fit_shape(value, resolved[key])
            else:
                report.warnings.append(f"{name}: '{key}' is not a filament setting, skipped")
        json_path.write_text(json.dumps(body, indent=4) + "\n", encoding="utf-8")
        info = (f"sync_info = \nuser_id = {user.name}\nsetting_id = GFUS{secrets.token_hex(8)}\n"
                f"base_id = {resolved.get('setting_id', '')}\nupdated_time = {int(time.time())}\n")
        (target / f"{name}.info").write_text(info, encoding="utf-8")
        report.installed.append(name)
    return report
