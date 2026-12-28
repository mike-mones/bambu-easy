"""Choose Bambu filament presets for a print."""
from __future__ import annotations

from .presets import Machine, PresetNotFoundError, PresetStore, family
from .printer import Spool


def _strip_leading_words(name: str):
    """'My PLA Matte' -> 'My PLA Matte', 'PLA Matte', 'Matte'."""
    words = family(name).split()
    for start in range(len(words)):
        yield " ".join(words[start:])


def map_source_filament(store: PresetStore, machine: Machine, name: str = "",
                        filament_id: str = "", material: str = "") -> str:
    """Find the preset on ``machine`` that matches a filament used by another project.

    Tries Bambu's filament id first, then the preset's name (dropping leading words
    so a renamed user preset like 'My PLA Matte' still finds 'Bambu PLA Matte'),
    then falls back to Bambu's generic preset for the material type.
    """
    if filament_id:
        try:
            return store.select_filament(machine, filament_id=filament_id, material=material)
        except PresetNotFoundError:
            pass
    for query in _strip_leading_words(name):
        if len(query) < 3:
            continue
        try:
            return store.select_filament(machine, query=query, exact=True, material=material)
        except PresetNotFoundError:
            continue
    if material:
        try:
            return store.select_filament(machine, query=f"Generic {material}", exact=True, material=material)
        except PresetNotFoundError:
            pass
    label = name or filament_id or material or "unknown filament"
    raise PresetNotFoundError(
        f"No compatible filament preset on {machine.name} matches {label!r}. "
        "Run `bambu-easy --list-filaments` and select a preset with -f."
    )


def preset_for_spool(store: PresetStore, machine: Machine, spool: Spool) -> str | None:
    """The preset for a loaded AMS spool, or None when nothing sensible matches."""
    try:
        return map_source_filament(store, machine, name=spool.name, filament_id=spool.filament_id,
                                   material=spool.material)
    except PresetNotFoundError:
        return None


def pick_spool(store: PresetStore, machine: Machine, spools: list[Spool],
               slot_hint: str | None = None) -> tuple[Spool, str] | None:
    """Pick the spool to print with: the requested slot, else the fullest loaded one."""
    loaded = [s for s in spools if s.loaded]
    if slot_hint:
        loaded = [s for s in loaded if s.slot.upper() == slot_hint.upper()]
    candidates = []
    for spool in loaded:
        preset = preset_for_spool(store, machine, spool)
        if preset:
            candidates.append((spool, preset))
    if not candidates:
        return None
    return max(candidates, key=lambda pair: pair[0].remain)
