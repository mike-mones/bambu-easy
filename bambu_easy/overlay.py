"""Edit a project's settings after Bambu Studio has applied the printer, process and filament presets.

Everything here keeps the *shape* of each value (string vs list, list length) that
Studio produced, because Studio's GUI rejects a project whose per-filament arrays
disagree about how many filaments it has.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Process settings tied to the nozzle size. Not carried over when the nozzle changes.
_NOZZLE_TIED = re.compile(r"(line_width|layer_height|print_height|min_layer|max_layer)")
# Process settings tied to the printer's motion system. Not carried to another model or nozzle.
_PRINTER_TIED = re.compile(r"(_speed$|acceleration|jerk|volumetric|_flow$|pressure_advance)")
# Never copied from a source project: they name presets, which we have just re-chosen.
_NEVER_CARRY = {"print_settings_id", "filament_settings_id", "printer_settings_id",
                "print_compatible_printers", "inherits", "from", "different_settings_to_system"}


@dataclass
class SlotInfo:
    """What one filament slot ended up as, used to match config overrides."""
    preset: str      # Bambu preset name, e.g. "Bambu PLA Matte @BBL P2S"
    family: str      # "Bambu PLA Matte"
    material: str    # "PLA"


def to_setting_value(value):
    """Bambu stores every setting as a string, or a list of strings."""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return f"{value:g}"
    if isinstance(value, list):
        return [to_setting_value(v) for v in value]
    return str(value)


def fit_shape(value, current):
    """Make ``value`` look like ``current``: same scalar/list kind and same list length."""
    value = to_setting_value(value)
    if isinstance(current, list):
        items = value if isinstance(value, list) else [value]
        if not items:
            return current
        if len(items) >= len(current):
            return items[: len(current)]
        return items + [items[-1]] * (len(current) - len(items))
    if isinstance(value, list):
        return value[0] if value else current
    return value


def set_setting(settings: dict, key: str, value) -> bool:
    """Set ``key`` when Studio's own output already has it. Unknown keys are ignored."""
    if key not in settings:
        return False
    fitted = fit_shape(value, settings[key])
    if settings[key] == fitted:
        return False
    settings[key] = fitted
    return True


def set_slot_setting(settings: dict, key: str, value, slot: int, slots: int) -> bool:
    """Set a per-filament ``key`` for one slot only.

    Studio stores per-filament lists slot after slot, with one entry per nozzle
    variant inside each slot's block, so slot N owns ``len(list) / slots`` entries.
    """
    current = settings.get(key)
    if not isinstance(current, list) or slots <= 1:
        return set_setting(settings, key, value)
    width = len(current) // slots if len(current) % slots == 0 else 1
    start = slot * width
    if width == 0 or start + width > len(current):
        return False
    block = current[start:start + width]
    fitted = fit_shape(value, block)
    if block == fitted:
        return False
    current[start:start + width] = fitted
    return True


def mark_modified(settings: dict, keys, slot: int | None = None) -> None:
    """Record keys in ``different_settings_to_system`` the way Studio's GUI does.

    The list is ``[process, filament_1, ..., filament_N, printer]``, each a ';'-joined
    set of keys changed from the system preset.
    """
    slots = max(1, len(settings.get("filament_settings_id", []) or []))
    wanted = slots + 2
    diff = settings.get("different_settings_to_system")
    diff = list(diff) if isinstance(diff, list) else []
    diff = (diff + [""] * wanted)[:wanted] if len(diff) < wanted else diff
    index = 0 if slot is None else slot + 1
    existing = [k for k in diff[index].split(";") if k]
    for key in keys:
        if key not in existing:
            existing.append(key)
    diff[index] = ";".join(existing)
    settings["different_settings_to_system"] = diff


def process_customs(source: dict) -> dict:
    """The process settings a designer changed from the system preset, with their values."""
    diff = source.get("different_settings_to_system")
    if not isinstance(diff, list) or not diff or not diff[0]:
        return {}
    return {k: source[k] for k in diff[0].split(";") if k in source and k not in _NEVER_CARRY}


def carry_customs(customs: dict, out: dict, same_printer: bool, same_nozzle: bool) -> tuple[list[str], list[str]]:
    """Re-apply a designer's process changes on a retargeted project.

    Retargeting loads a fresh process preset, which would otherwise wipe the
    designer's walls, infill, supports and so on. Settings that only make sense
    on the original nozzle or printer are left at the new preset's values.
    """
    applied, skipped = [], []
    for key, value in customs.items():
        if key in _NEVER_CARRY:
            continue
        if _NOZZLE_TIED.search(key) and not same_nozzle:
            skipped.append(key)
        elif _PRINTER_TIED.search(key) and not (same_printer and same_nozzle):
            skipped.append(key)
        elif key not in out:
            skipped.append(key)
        else:
            set_setting(out, key, value)
            applied.append(key)
    return applied, skipped


def restore_prime_tower(source: dict, out: dict) -> bool:
    """Undo Studio's command line switching the prime tower off for a multi-colour project.

    When every slot is loaded with the same filament preset, the command line assumes
    all colours were mapped to one spool and turns the prime tower off
    (``disable_wipe_tower_after_mapping`` in BambuStudio.cpp). It keeps the tower when
    the slots have different colours, but only learns the colours from an option that
    also recalculates the designer's flush volumes. This applies the same colour rule.
    """
    if str(source.get("enable_prime_tower")) != "1" or str(out.get("enable_prime_tower")) != "0":
        return False
    source_diff = source.get("different_settings_to_system")
    if isinstance(source_diff, list) and source_diff and "enable_prime_tower" in source_diff[0].split(";"):
        return False
    colours = {str(c).upper() for c in out.get("filament_colour", []) or [] if c}
    if len(colours) < 2:
        return False
    out["enable_prime_tower"] = "1"
    diff = out.get("different_settings_to_system")
    if isinstance(diff, list) and diff:
        diff[0] = ";".join(k for k in diff[0].split(";") if k and k != "enable_prime_tower")
    return True


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9+]+", "", text.lower())


def selector_matches(selector: str, slot: SlotInfo) -> bool:
    if selector.strip() == "*":
        return True
    wanted = _squash(selector)
    names = {_squash(slot.family), _squash(re.sub(r"^(bambu|generic)\s+", "", slot.family, flags=re.I)),
             _squash(slot.preset), _squash(slot.material)}
    return wanted in names


def _selector_rank(selector: str) -> int:
    """Apply broad selectors first so specific ones win."""
    if selector.strip() == "*":
        return 0
    return 2 if " " in selector.strip() or "+" in selector else 1


def apply_filament_overrides(settings: dict, slots: list[SlotInfo], overrides: dict[str, dict]) -> dict[int, list[str]]:
    """Apply config filament overrides to every matching slot. Returns {slot: keys_changed}."""
    changed: dict[int, list[str]] = {}
    for index, slot in enumerate(slots):
        for selector in sorted(overrides, key=_selector_rank):
            if not selector_matches(selector, slot):
                continue
            for key, value in overrides[selector].items():
                if key in settings:
                    set_slot_setting(settings, key, value, index, len(slots))
                    changed.setdefault(index, [])
                    if key not in changed[index]:
                        changed[index].append(key)
    for index, keys in changed.items():
        mark_modified(settings, keys, slot=index)
    return changed


def apply_process_overrides(settings: dict, overrides: dict) -> list[str]:
    applied = []
    for key, value in overrides.items():
        if key in settings:
            set_setting(settings, key, value)
            applied.append(key)
    if applied:
        mark_modified(settings, applied)
    return applied


def set_filament_colors(settings: dict, color: str, slots: list[int] | None = None) -> None:
    current = settings.get("filament_colour")
    if not isinstance(current, list) or not current:
        return
    targets = range(len(current)) if slots is None else slots
    for i in targets:
        if 0 <= i < len(current):
            current[i] = color
