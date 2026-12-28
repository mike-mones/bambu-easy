"""bambu-easy command line."""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

from . import __version__
from .config import BED_TYPES, Config, ConfigError, config_path, load_config
from .filaments import pick_spool
from .pipeline import default_output, inspect_source, prepare_3mf
from .presets import (QUALITY_TIERS, Machine, PresetNotFoundError, PresetStore, UnsupportedPrinterError,
                      fmt_nozzle)
from .printer import (PrinterError, PrinterStatus, dual_nozzle_model_from_serial, model_from_serial,
                      query_printer)
from .studio import StudioInstall, StudioNotFoundError, find_studio
from .threemf import ThreeMFError
from .userpresets import install_override_presets
from .validate import ValidationError


def _info(msg: str) -> None:
    print(msg)


def _ok(msg: str) -> None:
    print(f"✅ {msg}")


def _warn(msg: str) -> None:
    print(f"⚠️  {msg}")


def _fail(msg: str) -> None:
    print(f"❌ {msg}", file=sys.stderr)


def _open_studio() -> tuple[StudioInstall, PresetStore] | None:
    try:
        studio = find_studio()
    except StudioNotFoundError as exc:
        _fail(str(exc))
        return None
    if studio.system_root is None:
        _fail("Bambu Studio has not set up its preset library yet. Open Bambu Studio once, "
              "pick your printer in its first-run window, then run bambu-easy again.")
        return None
    return studio, PresetStore(studio.system_root)


def configured_model(config: Config, store: PresetStore) -> str | None:
    """The printer model from config, or inferred from the serial number."""
    printer = config.printer
    if not printer:
        return None
    if printer.model:
        return store.resolve_model(printer.model)
    dual = dual_nozzle_model_from_serial(printer.serial)
    if dual:
        raise UnsupportedPrinterError(
            f"Your printer looks like a {dual}, which has two toolheads. "
            "bambu-easy supports single-toolhead printers for now.")
    model = model_from_serial(printer.serial)
    return store.resolve_model(model) if model else None


def poll_printer(config: Config, timeout: float = 6.0) -> tuple[PrinterStatus | None, str | None]:
    """Query the live printer. Returns (status, reason_if_unavailable)."""
    printer = config.printer
    if not printer or not printer.can_connect:
        return None, None
    try:
        return query_printer(printer.ip, printer.access_code, timeout=timeout), None
    except PrinterError as exc:
        return None, f"{exc.kind}: {exc}"


def cmd_list_printers() -> int:
    opened = _open_studio()
    if not opened:
        return 2
    studio, store = opened
    print(f"Single-toolhead printers in Bambu Studio {studio.version or ''}:".replace("  ", " "))
    for model in store.models():
        print(f"  {model:<26} nozzles: {', '.join(store.nozzles_for(model))} mm")
    dual = sorted({m.model for m in store.machines() if not m.single_toolhead})
    if dual:
        print(f"Not supported yet (more than one toolhead): {', '.join(dual)}")
    return 0


def cmd_list_filaments(config: Config, printer_arg: str | None, nozzle_arg: str | None) -> int:
    opened = _open_studio()
    if not opened:
        return 2
    _, store = opened
    try:
        model = store.resolve_model(printer_arg) if printer_arg else configured_model(config, store)
        if not model:
            _fail("Tell me which printer: bambu-easy --list-filaments --printer P2S")
            return 2
        machine = store.machine_for(model, nozzle_arg or "0.4")
    except PresetNotFoundError as exc:
        _fail(str(exc))
        return 2
    print(f"Filaments Bambu Studio offers for {machine.name} (use with -f):")
    for name in store.filament_families(machine):
        print(f"  {name.removeprefix('Bambu ')}")
    return 0


def cmd_install_presets(config: Config, overwrite: bool) -> int:
    opened = _open_studio()
    if not opened:
        return 2
    studio, store = opened
    if not config.filament_overrides:
        print("No filament_overrides in your config, so there is nothing to install.")
        print(f"Config file: {config.path or config_path()}")
        return 0
    try:
        model = configured_model(config, store)
    except PresetNotFoundError as exc:
        _fail(str(exc))
        return 2
    if not model:
        _fail("Set your printer first: bambu-easy --setup")
        return 2
    report = install_override_presets(studio, store, config, model, overwrite=overwrite)
    for name in report.installed:
        _ok(f"Installed: {name}")
    for name in report.unchanged:
        print(f"⏭  Already there: {name}")
    for warning in report.warnings:
        _warn(warning)
    if report.target:
        print(f"Folder: {report.target}")
    if report.installed:
        print("ℹ️  Quit and re-open Bambu Studio so it picks up the new presets.")
    return 0 if report.target else 2


def cmd_doctor(config: Config) -> int:
    print("bambu-easy doctor")
    print("─────────────────")
    code = 0
    try:
        studio = find_studio()
    except StudioNotFoundError as exc:
        _fail(str(exc))
        return 1
    _ok(f"Bambu Studio {studio.version or '(version unknown)'}: {studio.cli_path}")
    if studio.system_root is None:
        _warn(f"No preset library at {studio.data_dir}. Open Bambu Studio once to create it.")
        return 1
    store = PresetStore(studio.system_root)
    _ok(f"Preset library found ({len(store.models())} single-toolhead printers)")
    print("    Keep Bambu Studio up to date. Old versions reject valid files and miss newer printers.")

    where = config.path or config_path()
    if config.legacy:
        _warn(f"Using the old config at {where}. Run `bambu-easy --setup` to move it to {config_path()}")
    elif config.printer:
        _ok(f"Config: {where}")
    else:
        _warn(f"No config yet ({config_path()}). Run `bambu-easy --setup`. Files can still be prepared without it.")

    try:
        model = configured_model(config, store)
    except PresetNotFoundError as exc:
        _fail(str(exc))
        return 1
    if model:
        _ok(f"Printer: {model} (nozzles {', '.join(store.nozzles_for(model))} mm)")
    elif config.printer:
        _warn("Could not tell which printer this is. Add \"model\" to the config or re-run `bambu-easy --setup`.")
        code = 1

    if config.printer and config.printer.can_connect:
        print("Polling the printer over MQTT (up to 8s)...")
        status, reason = poll_printer(config, timeout=8.0)
        if status is None:
            _warn(f"Printer not available: {reason}")
            print("    bambu-easy still works. It falls back to the settings in the file itself.")
        else:
            _ok(f"Printer online, {status.nozzle or '?'}mm nozzle ({status.nozzle_type or '?'})")
            for spool in (s for s in status.spools if s.loaded):
                print(f"      {spool.slot}: {spool.name or spool.material}  ({spool.remain if spool.remain >= 0 else '?'}%)")
    elif config.printer:
        print("    No LAN access code saved, so live printer features are off.")

    if config.filament_overrides:
        from .userpresets import installed_override_presets
        have = installed_override_presets(studio)
        print(f"    Filament overrides for: {', '.join(sorted(config.filament_overrides))}. "
              "They are written into every file bambu-easy prepares.")
        if have:
            _ok(f"{len(have)} optional bambu-easy filament preset(s) installed in Bambu Studio")
    return code


def cmd_self_test(config: Config, skip_validate: bool, debug: bool,
                  printer: str | None = None, nozzle: str | None = None) -> int:
    opened = _open_studio()
    if not opened:
        return 2
    studio, store = opened
    fixture = Path(__file__).resolve().parent / "data" / "squish_test.3mf"
    if not fixture.is_file():
        _fail(f"Bundled test file missing: {fixture}")
        return 2
    try:
        model = store.resolve_model(printer) if printer else configured_model(config, store)
        if not model:
            models = store.models()
            if not models:
                raise PresetNotFoundError("No single-toolhead printer profiles found in Bambu Studio.")
            model = models[0]
        sizes = store.nozzles_for(model)
        default_size = "0.4" if "0.4" in sizes else sizes[0]
        machine = store.machine_for(model, nozzle or config.default("nozzle") or default_size)
    except PresetNotFoundError as exc:
        _fail(str(exc))
        return 2
    print(f"Self-test: preparing the bundled file for {machine.name}")
    with tempfile.TemporaryDirectory(prefix="bambu_easy_selftest_") as tmp:
        out = Path(tmp) / "selftest_ready.3mf"
        try:
            result = prepare_3mf(studio, store, str(fixture), str(out), machine,
                                 validate=not skip_validate, filament="PLA Basic")
        except (ValidationError, PresetNotFoundError, ThreeMFError) as exc:
            _fail(f"Self-test failed: {exc}")
            return 2
        except Exception as exc:  # noqa: BLE001 - surface anything unexpected
            _fail(f"Internal error: {type(exc).__name__}: {exc}")
            if debug:
                traceback.print_exc()
            return 2
    _ok(f"Prepared with {', '.join(sorted(set(result.filaments)))}")
    if result.slice_ok is None:
        _warn("Slice check skipped")
    else:
        _ok(result.slice_message)
    _ok("Self-test passed")
    return 0


def _target_model(args, config: Config, store: PresetStore, source_model: str | None) -> tuple[str, str, bool]:
    """Return the target, its origin and whether the configured printer can supply live data."""
    try:
        saved = configured_model(config, store)
    except PresetNotFoundError:
        if not args.printer:
            raise
        saved = None
    if args.printer:
        model = store.resolve_model(args.printer)
        return model, "--printer", model == saved
    if saved:
        return saved, "your config", True
    if source_model:
        return store.resolve_model(source_model), "taken from the file, no printer in your config", False
    raise PresetNotFoundError("I don't know which printer to prepare for. Run `bambu-easy --setup`, "
                              "or pass --printer P2S (or P1S, A1, X1C ...).")


def _choose_nozzle(args, config: Config, store: PresetStore, model: str,
                   source_nozzle: str | None, status: PrinterStatus | None) -> tuple[Machine, str]:
    attached = fmt_nozzle(status.nozzle) if status and status.nozzle else None
    if args.nozzle:
        nozzle, why = fmt_nozzle(args.nozzle), "--nozzle"
    elif source_nozzle:
        nozzle, why = source_nozzle, "set in the file"
    elif attached:
        nozzle, why = attached, "attached to the printer"
    else:
        nozzle, why = fmt_nozzle(config.default("nozzle", "0.4")), "default"
    machine = store.machine_for(model, nozzle)
    if attached:
        verdict = "matches the attached nozzle" if attached == nozzle else f"MISMATCH, printer has {attached}mm"
        why += f", {verdict}"
    return machine, f"Nozzle: {nozzle}mm ({why})"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bambu-easy",
        description="Prepare a 3MF for your Bambu Lab printer: right nozzle, filament and printer "
                    "profile, designer settings kept, checked by a real slice.",
        epilog="Run `bambu-easy --doctor` to check your setup.",
    )
    parser.add_argument("input", nargs="?", help="3MF project to prepare (for example a MakerWorld download)")
    parser.add_argument("-o", "--output", help="Where to write the result. Default: <name>_ready.3mf")
    parser.add_argument("-p", "--printer", help="Printer model, for example P2S, P1S, A1, X1C. "
                                                "Default: from your config, else from the file.")
    parser.add_argument("-n", "--nozzle", help="Nozzle diameter in mm. Default: from the file.")
    parser.add_argument("-f", "--filament", help='Filament name, for example "PLA Matte". '
                                                  "See --list-filaments. Default: loaded AMS spool or the file's own.")
    parser.add_argument("-q", "--quality", choices=QUALITY_TIERS, default=None,
                        help="Replace the designer's quality settings with a tier. Default: keep them.")
    parser.add_argument("--slot", help='Use a live AMS slot for a single-filament project, for example "A2".')
    parser.add_argument("--color", help="Filament colour as #RRGGBB. Default: the project's or the AMS spool's.")
    parser.add_argument("--bed", choices=BED_TYPES, help="Build plate type. Default: from config or the file.")
    parser.add_argument("--skip-bs-validate", action="store_true",
                        help="Skip the headless slice check (faster, less safe).")
    parser.add_argument("--force", action="store_true", help="Go ahead even if the nozzle does not match the printer.")
    parser.add_argument("--no-open", dest="auto_open", action="store_false",
                        help="Do not open the result in Bambu Studio.")
    parser.set_defaults(auto_open=True)
    parser.add_argument("--setup", action="store_true", help="Interactive first-time setup.")
    parser.add_argument("--doctor", action="store_true", help="Check Bambu Studio, config and printer connection.")
    parser.add_argument("--self-test", action="store_true", help="Prepare the bundled test file end to end.")
    parser.add_argument("--install-presets", action="store_true",
                        help="Optional: also add your filament overrides to Bambu Studio as named presets.")
    parser.add_argument("--list-printers", action="store_true", help="Show supported printers and nozzles.")
    parser.add_argument("--list-filaments", action="store_true", help="Show filaments available for your printer.")
    parser.add_argument("--debug", action="store_true", help="Show full tracebacks.")
    parser.add_argument("--version", action="version", version=f"bambu-easy {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        config = load_config()
    except ConfigError as exc:
        _fail(str(exc))
        return 2

    if args.setup:
        from .setup_wizard import run_setup
        return run_setup(config)
    if args.list_printers:
        return cmd_list_printers()
    if args.list_filaments:
        return cmd_list_filaments(config, args.printer, args.nozzle)
    if args.install_presets:
        return cmd_install_presets(config, overwrite=False)
    if args.doctor:
        return cmd_doctor(config)
    if args.self_test:
        return cmd_self_test(config, args.skip_bs_validate, args.debug, args.printer, args.nozzle)
    if not args.input:
        build_parser().print_help()
        return 0

    source = args.input
    if not os.path.exists(source):
        _fail(f"Input file not found: {source}")
        return 2
    output = args.output or default_output(source)
    if os.path.abspath(output) == os.path.abspath(source):
        _fail("The output must be a different file from the input.")
        return 2

    opened = _open_studio()
    if not opened:
        return 2
    studio, store = opened
    if config.legacy:
        _warn(f"Reading the old config at {config.path}. `bambu-easy --setup` moves it to {config_path()}.")

    try:
        _info(f"🔍 Reading {source}")
        info = inspect_source(source)
        model, origin, use_live = _target_model(args, config, store, info.model)
        if args.slot and (args.filament or info.slots != 1):
            _fail("--slot requires a single-filament project without -f.")
            return 2
        status, reason = poll_printer(config) if use_live else (None, None)
        if not use_live and config.printer and config.printer.can_connect:
            _info("The saved printer is not the target. Its nozzle and AMS will not be used.")
        if status is not None:
            _ok(f"Live printer online, {status.nozzle or '?'}mm nozzle")
        elif reason:
            _warn(f"Live printer unavailable ({reason}).")
        if args.slot and status is None:
            _fail("--slot requires a live connection to the target printer. Check `bambu-easy --doctor`.")
            return 2
        machine, nozzle_reason = _choose_nozzle(args, config, store, model, info.nozzle, status)
        _info("🎯 Decisions:")
        print(f"    Printer: {model} ({origin})")
        print(f"    {nozzle_reason}")

        attached = fmt_nozzle(status.nozzle) if status and status.nozzle else None
        if attached and attached != machine.nozzle and not args.force:
            print()
            _fail("Nozzle mismatch")
            print(f"   This file needs a {machine.nozzle}mm nozzle but the printer has {attached}mm.")
            print(f"   Swap the nozzle and run again, run with -n {attached} to use what is attached,")
            print("   or add --force to continue anyway (not recommended).")
            return 1

        spool = None
        if status and info.slots == 1 and not args.filament:
            spool = pick_spool(store, machine, status.spools, args.slot)
            if args.slot and spool is None:
                _fail(f"AMS slot {args.slot} is empty or holds a filament I can't match.")
                return 2
            if spool is None and any(s.loaded for s in status.spools):
                _fail("No loaded AMS filament matches a compatible preset. Check --list-filaments or specify -f.")
                return 2
            if spool:
                print(f"    AMS slot: {spool[0].slot} ({spool[1]})")

        quality = args.quality
        print(f"    Quality:  {quality or 'keep the file’s own settings'}")
        _info(f"🔧 Preparing for {machine.name}")
        result = prepare_3mf(
            studio, store, source, output, machine, config=config, tier=quality,
            filament=args.filament, spool=spool, color=args.color, bed_type=args.bed,
            validate=not args.skip_bs_validate, log=_info,
        )
    except (PresetNotFoundError, ThreeMFError) as exc:
        _fail(str(exc))
        return 2
    except ValidationError as exc:
        _fail(f"Bambu Studio did not accept the result: {exc}")
        print("   No output was written. Re-run with --debug for details, or open the original file")
        print("   in Bambu Studio to see what it complains about.")
        return 2
    except Exception as exc:  # noqa: BLE001 - last-resort message with a way to get the traceback
        _fail(f"Unexpected error: {type(exc).__name__}: {exc}. Please report it.")
        if args.debug:
            traceback.print_exc()
        return 2

    for label, preset in (("Process", result.process),):
        if preset:
            print(f"    {label}:  {preset}")
    print(f"    Filament: {', '.join(sorted(set(result.filaments)))}")
    for note in result.notes:
        print(f"🪄 {note}")
    if result.slice_ok is None:
        _warn("Slice check skipped (--skip-bs-validate)")
    else:
        print(f"🔬 Slice check: {result.slice_message}")

    print()
    _ok(f"Done! {output}")
    if args.auto_open:
        opened_ok, message = _open_in_default_app(output)
        if opened_ok:
            print(f"   🚀 Opening in Bambu Studio ({message}).")
        else:
            _warn(f"Could not open it automatically ({message}). Open the file in Bambu Studio.")
    print("   Slice in Bambu Studio and check Preview, the nozzle and filament mapping before printing.")
    return 0


def _open_in_default_app(path: str) -> tuple[bool, str]:
    """Open a file with the OS default app (Bambu Studio for .3mf). Never raises."""
    system = platform.system()
    try:
        if system == "Darwin":
            subprocess.run(["open", path], check=True, timeout=10)
            return True, "macOS open"
        if system == "Windows":
            os.startfile(path)  # type: ignore[attr-defined]
            return True, "Windows shell"
        if system == "Linux":
            if shutil.which("xdg-open") is None:
                return False, "xdg-open not installed"
            subprocess.run(["xdg-open", path], check=True, timeout=10)
            return True, "xdg-open"
        return False, f"unsupported platform: {system}"
    except subprocess.CalledProcessError as exc:
        return False, f"launcher exit {exc.returncode}"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"{type(exc).__name__}: {exc}"


if __name__ == "__main__":
    raise SystemExit(main())
