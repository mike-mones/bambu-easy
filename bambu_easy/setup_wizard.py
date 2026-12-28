"""Interactive `bambu-easy --setup`."""
from __future__ import annotations

import getpass
import re
import sys

from .config import Config, PrinterConfig, config_path, save_config
from .presets import PresetNotFoundError, PresetStore
from .printer import dual_nozzle_model_from_serial, model_from_serial
from .studio import StudioNotFoundError, find_studio

_IPV4_RE = re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$")
_SERIAL_RE = re.compile(r"^[A-Z0-9]{8,20}$", re.IGNORECASE)
_ACCESS_CODE_RE = re.compile(r"^[0-9A-Za-z]{8}$")


def _ask(prompt: str, default: str | None = None, validator=None, hint: str | None = None,
         *, secret: bool = False) -> str:
    if hint:
        print(f"   💡 {hint}")
    suffix = ""
    if default:
        suffix = " [Enter to keep saved code]" if secret else f" [{default}]"
    read = getpass.getpass if secret and sys.stdin.isatty() else input
    while True:
        try:
            value = read(f"   {prompt}{suffix}: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n   Stopped.")
            raise SystemExit(130)
        if not value and default is not None:
            value = default
        if not value:
            print("   ⚠️  Required.")
            continue
        if validator and not validator(value):
            print("   ⚠️  That doesn't look right. Try again.")
            continue
        return value


def _ask_yes_no(prompt: str, default: bool = True) -> bool:
    suffix = " [Y/n]" if default else " [y/N]"
    while True:
        try:
            value = input(f"   {prompt}{suffix}: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n   Stopped.")
            raise SystemExit(130)
        if not value:
            return default
        if value in ("y", "yes"):
            return True
        if value in ("n", "no"):
            return False
        print("   ⚠️  Please answer y or n.")


def _pick_model(store: PresetStore, current: str | None) -> str:
    models = store.models()
    print("   Which printer do you have?")
    for number, model in enumerate(models, 1):
        print(f"     {number:>2}. {model.removeprefix('Bambu Lab ')}")
    print("   (Printers with two toolheads, such as the H2D, are not supported yet.)")
    default = str(models.index(current) + 1) if current in models else None
    while True:
        answer = _ask("Number", default=default)
        if answer.isdigit() and 1 <= int(answer) <= len(models):
            return models[int(answer) - 1]
        print("   ⚠️  Pick one of the numbers above.")


def run_setup(config: Config) -> int:
    print("bambu-easy setup")
    print("════════════════")
    print()

    print("───── 1/3 · Bambu Studio ─────")
    try:
        studio = find_studio()
    except StudioNotFoundError as exc:
        print(f"   ❌ {exc}")
        return 2
    print(f"   ✅ Found Bambu Studio {studio.version or ''} at {studio.cli_path}".replace("  ", " "))
    print("   Tip: keep Bambu Studio updated (Help → Check for Updates). Old versions")
    print("   reject valid files and do not know newer printers.")
    print("   Tip: in Studio's first-run screen, pick only your printer and the filaments you own.")
    print("   That keeps its dropdowns short.")
    if studio.system_root is None:
        print("   ⚠️  Bambu Studio has not created its preset library yet.")
        print("      Open it once. In its first-run window, untick all printers except yours")
        print("      and untick filaments you do not own, then run this setup again.")
        return 2
    store = PresetStore(studio.system_root)
    print()

    print("───── 2/3 · Your printer ─────")
    existing = config.printer or PrinterConfig()
    keep = bool(config.printer) and _ask_yes_no(
        f"Keep the saved printer ({existing.model or existing.ip or 'saved settings'})?", default=True)
    if keep:
        printer = existing
    else:
        wants_live = _ask_yes_no(
            "Connect to the printer over your network? (reads the attached nozzle and AMS spools)", default=True)
        printer = PrinterConfig()
        if wants_live:
            print()
            print("   On the printer's touchscreen: Settings (gear) → WLAN shows the IP address.")
            printer.ip = _ask("Printer IP address", default=existing.ip or None,
                              validator=lambda v: _IPV4_RE.match(v) is not None, hint="Looks like 192.168.1.50")
            print()
            print("   Settings → Device (or General) → Device Info shows the serial number.")
            printer.serial = _ask("Printer serial number", default=existing.serial or None,
                                  validator=lambda v: _SERIAL_RE.match(v) is not None,
                                  hint="15 characters. The first 3 identify the model.")
            print()
            print("   The 8-character access code is on the printer at Settings → LAN Only")
            print("   (or in Bambu Studio: Device → Settings). You do NOT need to turn LAN Only on.")
            same_device = printer.ip == existing.ip and printer.serial.upper() == existing.serial.upper()
            printer.access_code = _ask("Access code (8 characters)", secret=True,
                                       default=existing.access_code if same_device and existing.access_code else None,
                                       validator=_ACCESS_CODE_RE.fullmatch)
            dual = dual_nozzle_model_from_serial(printer.serial)
            if dual:
                print(f"   ❌ That serial belongs to a {dual}, which has two toolheads. "
                      "bambu-easy supports single-toolhead printers for now.")
                return 2
        guess = model_from_serial(printer.serial) if printer.serial else None
        model = None
        if guess:
            try:
                model = store.resolve_model(guess)
                print(f"   ✅ Your serial number says this is a {model}.")
            except PresetNotFoundError:
                model = None
        if model is None:
            model = _pick_model(store, None)
        printer.model = model

    config.printer = printer
    saved = save_config(config)
    config.path = saved
    config.legacy = False
    print(f"   ✅ Saved {saved}")
    print()

    print("───── 3/3 · Health check ─────")
    from .cli import cmd_doctor
    code = cmd_doctor(config)
    print()
    if code == 0:
        print("✅ Setup complete. Try it:  bambu-easy <some_makerworld_file.3mf>")
    else:
        print("⚠️  Setup finished with warnings. Fix what is flagged above, then run: bambu-easy --doctor")
    print(f"   Your config file ({config_path()}) can also hold filament and process overrides.")
    print("   See the README section 'Your own filament settings'.")
    return code
