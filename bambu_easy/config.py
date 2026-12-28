"""Per-user configuration for bambu-easy.

The config lives in the user's own config folder, never inside the repo or the
installed package, so it survives upgrades and is the same for editable and
regular installs::

    macOS    ~/Library/Application Support/bambu-easy/config.json
    Windows  %APPDATA%\\bambu-easy\\config.json
    Linux    ~/.config/bambu-easy/config.json     (or $XDG_CONFIG_HOME)

Set BAMBU_EASY_CONFIG_DIR to use a different folder.
"""
from __future__ import annotations

import json
import os
import platform
from dataclasses import dataclass, field
from pathlib import Path

ENV_CONFIG_DIR = "BAMBU_EASY_CONFIG_DIR"
CONFIG_FILENAME = "config.json"
LEGACY_FILENAME = "printer_config.json"

BED_TYPES = ("Cool Plate", "Engineering Plate", "High Temp Plate", "Textured PEI Plate",
             "Supertack Plate")


class ConfigError(Exception):
    """The config file is unreadable or invalid."""


@dataclass
class PrinterConfig:
    model: str | None = None  # e.g. "Bambu Lab P2S". Inferred from the serial when absent.
    ip: str = ""
    access_code: str = field(default="", repr=False)
    serial: str = ""

    @property
    def can_connect(self) -> bool:
        return bool(self.ip and self.access_code)


@dataclass
class Config:
    printer: PrinterConfig | None = None
    defaults: dict = field(default_factory=dict)
    # selector -> {setting: value}. Selector is a filament name ("PLA Matte"), a
    # material type ("PLA") or "*" for every filament.
    filament_overrides: dict[str, dict] = field(default_factory=dict)
    # Process settings applied after the quality preset, e.g. {"wall_loops": 4}.
    process_overrides: dict = field(default_factory=dict)
    path: Path | None = None
    legacy: bool = False  # True when loaded from an old printer_config.json

    def default(self, key: str, fallback=None):
        return self.defaults.get(key, fallback)


def config_dir() -> Path:
    override = os.environ.get(ENV_CONFIG_DIR)
    if override:
        return Path(override).expanduser()
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library/Application Support/bambu-easy"
    if system == "Windows":
        appdata = os.environ.get("APPDATA")
        return (Path(appdata) if appdata else Path.home() / "AppData/Roaming") / "bambu-easy"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / "bambu-easy"


def config_path() -> Path:
    return config_dir() / CONFIG_FILENAME


def _legacy_candidates() -> list[Path]:
    # Older versions kept printer_config.json in the working directory or repo root.
    return [Path.cwd() / LEGACY_FILENAME, Path(__file__).resolve().parent.parent / LEGACY_FILENAME]


def _printer_from_dict(data: dict) -> PrinterConfig | None:
    ip = data.get("ip") or data.get("printer_ip") or ""
    code = data.get("access_code") or ""
    model = data.get("model")
    if not model and not (ip and code):
        return None
    return PrinterConfig(model=model, ip=str(ip), access_code=str(code), serial=str(data.get("serial", "")))


def load_config(path: str | os.PathLike | None = None) -> Config:
    """Load the config. Returns an empty Config when no file exists yet."""
    target = Path(path) if path else config_path()
    if target.is_file():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError(f"{target} could not be read: {exc}") from exc
        if not isinstance(data, dict):
            raise ConfigError(f"{target} must contain a JSON object")
        printer_data = data.get("printer")
        overrides = data.get("filament_overrides", {})
        process = data.get("process_overrides", {})
        defaults = data.get("defaults", {})
        for label, value, kind in (("filament_overrides", overrides, dict), ("process_overrides", process, dict),
                                   ("defaults", defaults, dict)):
            if not isinstance(value, kind):
                raise ConfigError(f"{target}: '{label}' must be an object")
        for selector, settings in overrides.items():
            if not isinstance(settings, dict):
                raise ConfigError(f"{target}: filament_overrides['{selector}'] must be an object")
        printer = _printer_from_dict(printer_data) if isinstance(printer_data, dict) else None
        return Config(printer=printer, defaults=defaults, filament_overrides=overrides,
                      process_overrides=process, path=target)

    if path is None:
        for legacy in _legacy_candidates():
            if legacy.is_file():
                try:
                    printer = _printer_from_dict(json.loads(legacy.read_text(encoding="utf-8")))
                except (OSError, json.JSONDecodeError):
                    continue
                if printer:
                    return Config(printer=printer, path=legacy, legacy=True)
    return Config(path=target)


def save_config(cfg: Config, path: str | os.PathLike | None = None) -> Path:
    target = Path(path) if path else (cfg.path if cfg.path and not cfg.legacy else config_path())
    target.parent.mkdir(parents=True, exist_ok=True)
    data: dict = {}
    if cfg.printer:
        printer = {}
        if cfg.printer.model:
            printer["model"] = cfg.printer.model
        if cfg.printer.ip:
            printer["ip"] = cfg.printer.ip
        if cfg.printer.access_code:
            printer["access_code"] = cfg.printer.access_code
        if cfg.printer.serial:
            printer["serial"] = cfg.printer.serial
        data["printer"] = printer
    if cfg.defaults:
        data["defaults"] = cfg.defaults
    if cfg.filament_overrides:
        data["filament_overrides"] = cfg.filament_overrides
    if cfg.process_overrides:
        data["process_overrides"] = cfg.process_overrides
    # Created with owner-only permissions from the start because it holds the LAN access code.
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, indent=2) + "\n")
    try:
        os.chmod(target, 0o600)  # also tightens a file that already existed
    except OSError:
        pass
    return target
