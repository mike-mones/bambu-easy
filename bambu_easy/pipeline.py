"""Prepare a 3MF for a printer: apply Bambu's own presets, keep the designer's choices, validate."""
from __future__ import annotations

import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import overlay
from .config import BED_TYPES, Config
from .filaments import map_source_filament
from .plate import ensure_on_plate, fit_plates_to_bed
from .presets import Machine, PresetStore, family, fmt_nozzle, process_class
from .printer import Spool
from .retarget import GCODE_TEMPLATE_KEYS, apply_presets
from .studio import StudioInstall
from .threemf import (build_item_count, plate_count, read_project_settings, write_project_settings)
from .userpresets import installed_override_presets, override_preset_name
from .validate import ValidationError, check_touched_settings, slice_check

_NOZZLE_SUFFIX = re.compile(r"\s+\d+(?:\.\d+)?\s*nozzle$", re.I)


@dataclass
class SourceInfo:
    path: str
    settings: dict
    model: str | None
    nozzle: str | None
    print_preset: str
    layer_height: float | None
    slots: int
    filament_names: list[str]
    filament_ids: list[str]
    filament_types: list[str]
    plates: int
    items: int


@dataclass
class PrepareResult:
    output: str
    machine: Machine
    process: str | None
    filaments: list[str]
    retargeted: bool
    plates: int
    notes: list[str] = field(default_factory=list)
    slice_ok: bool | None = None       # None when validation was skipped
    slice_message: str = ""


def _first(value, default: str = "") -> str:
    if isinstance(value, list):
        return str(value[0]) if value else default
    return str(value) if value not in (None, "") else default


def _as_list(value) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value]
    return [str(value)] if value not in (None, "") else []


def inspect_source(path: str | Path) -> SourceInfo:
    settings = read_project_settings(path)
    model = settings.get("printer_model") or None
    if not model:
        printer_id = _first(settings.get("printer_settings_id"))
        model = _NOZZLE_SUFFIX.sub("", printer_id).strip() or None
    nozzle = _first(settings.get("nozzle_diameter"))
    try:
        layer = float(_first(settings.get("layer_height")))
    except ValueError:
        layer = None
    names = _as_list(settings.get("filament_settings_id"))
    return SourceInfo(
        path=str(path), settings=settings, model=model,
        nozzle=fmt_nozzle(nozzle) if nozzle else None,
        print_preset=_first(settings.get("print_settings_id")),
        layer_height=layer, slots=max(1, len(names)),
        filament_names=names, filament_ids=_as_list(settings.get("filament_ids")),
        filament_types=_as_list(settings.get("filament_type")),
        plates=plate_count(path), items=build_item_count(path),
    )


def default_output(input_path: str) -> str:
    p = Path(input_path)
    return str(p.with_name(f"{p.stem}_ready{p.suffix}"))


def _slot_value(values: list[str], index: int) -> str:
    return values[index] if index < len(values) else ""


def prepare_3mf(
    studio: StudioInstall,
    store: PresetStore,
    source: str,
    output: str,
    machine: Machine,
    *,
    config: Config | None = None,
    tier: str | None = None,
    filament: str | None = None,
    spool: tuple[Spool, str] | None = None,
    color: str | None = None,
    bed_type: str | None = None,
    validate: bool = True,
    log: Callable[[str], None] | None = None,
) -> PrepareResult:
    """Apply presets for ``machine`` to ``source`` and write the result to ``output``.

    Without a quality tier the designer's process settings are kept. On the same
    printer and nozzle the project's process settings are not touched at all. When
    the printer or nozzle changes, Bambu's matching process preset is loaded and the
    designer's own changes are re-applied on top. A tier replaces them on request.
    """
    log = log or (lambda _msg: None)
    config = config or Config()
    info = inspect_source(source)
    notes: list[str] = []

    same_model = bool(info.model) and info.model.lower() == machine.model.lower()
    same_nozzle = info.nozzle == machine.nozzle
    retarget = not (same_model and same_nozzle)
    if retarget:
        log(f"Retargeting {info.model or 'unknown printer'} {info.nozzle or '?'}mm to {machine.name}")

    process: str | None = None
    carry = False
    if tier:
        process = store.select_process(machine, tier=tier)
    elif retarget:
        layer = info.layer_height
        if layer and info.nozzle and not same_nozzle:
            layer *= float(machine.nozzle) / float(info.nozzle)
        process = store.select_process(machine, layer_height=layer,
                                       prefer_class=process_class(info.print_preset) or "standard")
        carry = True

    slots = info.slots
    if filament:
        presets = [store.select_filament(machine, query=filament)] * slots
    elif spool and slots == 1:
        presets = [spool[1]]
    else:
        presets = [map_source_filament(store, machine, name=_slot_value(info.filament_names, i),
                                       filament_id=_slot_value(info.filament_ids, i),
                                       material=_slot_value(info.filament_types, i))
                   for i in range(slots)]
    if spool and slots > 1 and not filament:
        notes.append(f"{slots}-filament project keeps its own filaments. AMS slot {spool[0].slot} was not applied.")

    with tempfile.TemporaryDirectory(prefix="bambu_easy_") as work:
        retargeted = apply_presets(
            studio, store, source, work, presets,
            machine=machine.name if retarget else None, process=process,
        )
        settings = read_project_settings(retargeted)
        touched: set[str] = set()

        if carry:
            applied, skipped = overlay.carry_customs(
                overlay.process_customs(info.settings), settings, same_model, same_nozzle)
            overlay.mark_modified(settings, applied)
            touched.update(applied)
            if applied:
                notes.append(f"Kept the designer's settings: {', '.join(sorted(applied))}")
            if skipped:
                notes.append(f"Left at Bambu's values for this printer: {', '.join(sorted(skipped))}")

        if config.process_overrides:
            touched.update(overlay.apply_process_overrides(settings, config.process_overrides))

        bed = bed_type or config.default("bed_type")
        if bed:
            if bed not in BED_TYPES:
                raise ValidationError(f"Unknown bed type {bed!r}. Use one of: {', '.join(BED_TYPES)}")
            overlay.set_setting(settings, "curr_bed_type", bed)

        materials = _as_list(settings.get("filament_type"))
        slot_infos = [overlay.SlotInfo(preset=p, family=family(p), material=_slot_value(materials, i))
                      for i, p in enumerate(presets)]
        changed = overlay.apply_filament_overrides(settings, slot_infos, config.filament_overrides)
        if changed:
            # Bambu Studio 2.9 keeps these values when it opens the file, because each one is listed in
            # different_settings_to_system. A matching "<preset> bambu-easy" user preset is only used by
            # name when the user chose to install one.
            available = installed_override_presets(studio)
            ids = settings.get("filament_settings_id")
            for index in changed:
                name = override_preset_name(presets[index])
                if name in available and isinstance(ids, list) and index < len(ids):
                    ids[index] = name
            keys = sorted({key for keys in changed.values() for key in keys})
            notes.append(f"Applied your filament settings from config: {', '.join(keys)}")

        chosen_color = color or (spool[0].color if spool and slots == 1 and not filament else None)
        if chosen_color:
            overlay.set_filament_colors(settings, chosen_color)
        if overlay.restore_prime_tower(info.settings, settings):
            notes.append("Kept the prime tower on for this multi-colour project")

        staged = Path(work) / "staged.3mf"
        if retarget:
            notes.extend(fit_plates_to_bed(str(retargeted), info.settings, settings))
        write_project_settings(retargeted, staged, settings)
        moved, place_msg = ensure_on_plate(str(staged), settings)
        if moved:
            notes.append(f"Moved the object onto the plate: {place_msg}")

        _check_postconditions(info, str(staged), settings)
        if retarget:
            _check_machine_applied(settings, store.resolve("machine", machine.name), machine.name)
        errors = check_touched_settings(settings, touched)
        if errors:
            raise ValidationError("\n".join(errors))

        result = PrepareResult(output=output, machine=machine, process=process, filaments=presets,
                               retargeted=retarget, plates=max(1, plate_count(str(staged))), notes=notes)
        if validate:
            sliced = slice_check(studio, staged, expected_plates=result.plates)
            result.slice_ok = sliced.ok
            result.slice_message = sliced.message
            if not sliced.ok:
                raise ValidationError(sliced.message)
        shutil.move(str(staged), output)
    return result


def _check_postconditions(info: SourceInfo, staged: str, settings: dict) -> None:
    """Fail rather than hand over a project that lost plates, objects or filaments."""
    out_plates = plate_count(staged)
    if info.plates and out_plates != info.plates:
        raise ValidationError(f"the project had {info.plates} plate(s) but the result has {out_plates}")
    out_items = build_item_count(staged)
    if info.items and out_items != info.items:
        raise ValidationError(f"the project had {info.items} object(s) but the result has {out_items}")
    out_slots = len(settings.get("filament_settings_id", []) or [])
    if out_slots != info.slots:
        raise ValidationError(f"the project had {info.slots} filament(s) but the result has {out_slots}")


def _check_machine_applied(settings: dict, preset: dict, name: str) -> None:
    """Fail if a retargeted project kept parts of the old printer (bed shape or G-code)."""
    wrong = [key for key in ("printable_area", "printable_height", *GCODE_TEMPLATE_KEYS)
             if key in preset and _normalise(settings.get(key)) != _normalise(preset[key])]
    if wrong:
        raise ValidationError(f"the result does not fully use the {name} printer settings "
                              f"({', '.join(wrong)} differ)")


def _normalise(value):
    if isinstance(value, list):
        return [_normalise(v) for v in value]
    text = str(value if value is not None else "")
    try:
        return f"{float(text):g}"
    except ValueError:
        return text.replace("\r\n", "\n")
