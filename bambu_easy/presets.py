"""Read Bambu Studio's own presets so nothing printer-specific is hardcoded here.

Bambu ships a JSON preset for every machine, process (quality) and filament in
``<data dir>/system/BBL``. Each preset can ``inherits`` another, so a lookup
flattens the chain. Everything printer-, nozzle-, quality- and material-aware
in bambu-easy is derived from these files, which keeps it correct for any
Bambu printer and for newer Studio releases.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

KINDS = ("machine", "process", "filament")

# Layer height targets as a fraction of nozzle diameter for each quality tier.
TIER_LAYER_FRACTION = {"fast": 0.70, "standard": 0.50, "quality": 0.40, "premium": 0.30}
QUALITY_TIERS = tuple(TIER_LAYER_FRACTION)

_HEIGHT_RE = re.compile(r"^(\d+\.\d+)mm\b")


class PresetNotFoundError(Exception):
    """A requested preset does not exist in the installed Bambu Studio."""


class UnsupportedPrinterError(PresetNotFoundError):
    """The printer exists but is not a single-toolhead model."""


_MODEL_ALIASES = {"x1c": "x1carbon", "a1m": "a1mini", "bambulabx1c": "x1carbon"}


@dataclass(frozen=True)
class Machine:
    name: str          # e.g. "Bambu Lab P2S 0.4 nozzle"
    model: str         # e.g. "Bambu Lab P2S"
    nozzle: str        # bare diameter, e.g. "0.4"
    extruders: int     # 1 = single toolhead

    @property
    def single_toolhead(self) -> bool:
        return self.extruders == 1


def fmt_nozzle(value) -> str:
    """Normalise '0.40', '0.4mm' and 0.4 to '0.4'."""
    text = str(value).strip().lower().replace("mm", "").strip()
    try:
        return f"{float(text):g}"
    except ValueError:
        return text


def family(name: str) -> str:
    """'Bambu PLA Matte @BBL P2S 0.4 nozzle' -> 'Bambu PLA Matte'."""
    return name.split(" @", 1)[0].strip()


def process_layer_height(name: str) -> float | None:
    match = _HEIGHT_RE.match(name)
    return float(match.group(1)) if match else None


def process_class(name: str) -> str:
    """'0.20mm Standard @BBL P2S' -> 'standard'."""
    stem = family(name)
    return _HEIGHT_RE.sub("", stem).strip().lower()


class PresetStore:
    """Lazy, cached access to the system presets of one Bambu Studio install."""

    def __init__(self, system_root: Path):
        self.root = Path(system_root)
        self._raw: dict[tuple[str, str], dict] = {}
        self._resolved: dict[tuple[str, str], dict] = {}
        self._names: dict[str, dict[str, Path]] = {}
        self._compat_cache: dict[tuple[str, str], list[str]] = {}

    # -- file access -------------------------------------------------------
    def _name_index(self, kind: str) -> dict[str, Path]:
        if kind not in self._names:
            folder = self.root / kind
            self._names[kind] = {p.stem: p for p in folder.glob("*.json")} if folder.is_dir() else {}
        return self._names[kind]

    def names(self, kind: str) -> list[str]:
        return sorted(self._name_index(kind))

    def path(self, kind: str, name: str) -> Path:
        try:
            return self._name_index(kind)[name]
        except KeyError:
            raise PresetNotFoundError(f"{kind} preset {name!r} not found under {self.root}") from None

    def raw(self, kind: str, name: str) -> dict:
        key = (kind, name)
        if key not in self._raw:
            self._raw[key] = json.loads(self.path(kind, name).read_text(encoding="utf-8"))
        return self._raw[key]

    def resolve(self, kind: str, name: str) -> dict:
        """Return the preset flattened the way Bambu Studio does it.

        Studio starts from the fully resolved ``inherits`` parent, applies each preset
        named in ``include`` on top (templates holding G-code or per-nozzle values),
        then applies the preset's own keys (``PresetBundle.cpp``). Studio's command
        line does neither step for a file passed to it, so presets are flattened here.
        """
        cache_key = (kind, name)
        if cache_key not in self._resolved:
            self._resolved[cache_key] = self._flatten(kind, name, ())
        return dict(self._resolved[cache_key])

    def _flatten(self, kind: str, name: str, stack: tuple[str, ...]) -> dict:
        if name in stack:
            raise PresetNotFoundError(f"{kind} preset {name!r} inherits or includes itself")
        stack = stack + (name,)
        data = self.raw(kind, name)
        merged: dict = {}
        parent = data.get("inherits")
        if parent and parent in self._name_index(kind):
            merged.update(self._flatten(kind, parent, stack))
        for included in _names(data.get("include")):
            if included in self._name_index(kind):
                template = self._flatten(kind, included, stack)
                merged.update({k: v for k, v in template.items() if k not in _PRESET_META_KEYS})
        merged.update(data)
        merged["name"] = name
        return merged

    # -- machines ----------------------------------------------------------
    def machines(self) -> list[Machine]:
        found = []
        for name in self.names("machine"):
            data = self.raw("machine", name)
            if data.get("instantiation") != "true":
                continue
            resolved = self.resolve("machine", name)
            nozzles = resolved.get("nozzle_diameter")
            if not isinstance(nozzles, list) or not nozzles:
                continue
            found.append(Machine(
                name=name,
                model=str(resolved.get("printer_model") or name),
                nozzle=fmt_nozzle(nozzles[0]),
                extruders=len(nozzles),
            ))
        return found

    def models(self, single_toolhead_only: bool = True) -> list[str]:
        models = {m.model for m in self.machines() if m.single_toolhead or not single_toolhead_only}
        return sorted(models)

    def machine_for(self, model: str, nozzle: str) -> Machine:
        wanted = fmt_nozzle(nozzle)
        pool = [m for m in self.machines() if m.model.lower() == model.lower()]
        if not pool:
            raise PresetNotFoundError(
                f"Bambu Studio has no printer called {model!r}. Known single-toolhead "
                f"printers: {', '.join(self.models())}"
            )
        for machine in pool:
            if machine.nozzle == wanted:
                return machine
        sizes = ", ".join(sorted({m.nozzle for m in pool}))
        raise PresetNotFoundError(f"{model} has no {wanted}mm nozzle profile. Available: {sizes}mm")

    def nozzles_for(self, model: str) -> list[str]:
        return sorted({m.nozzle for m in self.machines() if m.model.lower() == model.lower()}, key=float)

    def resolve_model(self, text: str) -> str:
        """Turn 'p2s', 'X1C' or 'Bambu Lab A1 mini' into an installed single-toolhead model name."""
        wanted = _squash(text)
        wanted = _MODEL_ALIASES.get(wanted, wanted)
        if wanted.startswith("bambulab"):
            wanted = wanted[len("bambulab"):]
        machines = self.machines()
        keyed = {m.model: _squash(m.model).removeprefix("bambulab") for m in machines}
        exact = sorted({model for model, key in keyed.items() if key == wanted})
        loose = sorted({model for model, key in keyed.items() if wanted and (key.startswith(wanted))})
        hits = exact or (loose if len(loose) == 1 else [])
        if not hits:
            supported = ", ".join(self.models())
            raise PresetNotFoundError(f"Bambu Studio has no printer matching {text!r}. Supported: {supported}")
        model = hits[0]
        if not any(m.single_toolhead for m in machines if m.model == model):
            raise UnsupportedPrinterError(
                f"{model} has more than one toolhead. bambu-easy supports single-toolhead "
                f"printers for now: {', '.join(self.models())}")
        return model

    # -- compatibility-filtered listings ----------------------------------
    def _compatible(self, kind: str, machine_name: str) -> list[str]:
        cache_key = (kind, machine_name)
        if cache_key in self._compat_cache:
            return self._compat_cache[cache_key]
        out = []
        for name in self.names(kind):
            data = self.raw(kind, name)
            if data.get("instantiation") == "false":
                continue
            compat = data.get("compatible_printers")
            if compat is None:
                compat = self.resolve(kind, name).get("compatible_printers")
            if isinstance(compat, list) and machine_name in compat:
                out.append(name)
        self._compat_cache[cache_key] = out
        return out

    def process_presets(self, machine_name: str) -> list[str]:
        return [n for n in self._compatible("process", machine_name) if process_layer_height(n) is not None]

    def filament_presets(self, machine_name: str) -> list[str]:
        return self._compatible("filament", machine_name)

    # -- selection ---------------------------------------------------------
    def select_process(self, machine: Machine, tier: str | None = None,
                       layer_height: float | None = None,
                       prefer_class: str | None = None) -> str:
        """Pick a process preset for a machine by tier or by wanted layer height."""
        presets = self.process_presets(machine.name)
        if not presets:
            raise PresetNotFoundError(f"No process presets are compatible with {machine.name}")
        if tier is not None:
            if tier not in TIER_LAYER_FRACTION:
                raise ValueError(f"Unknown quality tier {tier!r}. Use one of: {', '.join(QUALITY_TIERS)}")
            layer_height = float(machine.nozzle) * TIER_LAYER_FRACTION[tier]
            prefer_class = "standard" if tier in ("fast", "standard") else "high quality"
        if layer_height is None:
            layer_height = float(machine.nozzle) * TIER_LAYER_FRACTION["standard"]
            prefer_class = prefer_class or "standard"

        def score(name: str):
            height = process_layer_height(name) or 0.0
            klass = process_class(name)
            return (round(abs(height - layer_height), 4), 0 if klass == prefer_class else 1, name)

        return min(presets, key=score)

    def select_filament(self, machine: Machine, query: str | None = None,
                        filament_id: str | None = None, exact: bool = False, *, material: str = "") -> str:
        """Find the filament preset for a machine by AMS filament id or free text."""
        presets = self.filament_presets(machine.name)
        if material:
            wanted_type = _squash(material)
            presets = [n for n in presets if any(
                _squash(t) == wanted_type for t in _names(self.resolve("filament", n).get("filament_type"))
            )]
        if filament_id:
            by_id = [n for n in presets if self.resolve("filament", n).get("filament_id") == filament_id]
            if by_id:
                return min(by_id, key=lambda n: (len(n), n))
        wanted = _squash(query or "")
        if wanted:
            scored = []
            for name in presets:
                fam = _squash(family(name))
                bare = _squash(re.sub(r"^(bambu|generic)\s+", "", family(name), flags=re.I))
                if wanted in (fam, bare):
                    scored.append((0 if fam.startswith("bambu") else 1, len(name), name))
                elif wanted in fam and not exact:
                    scored.append((2, len(name), name))
            if scored:
                return min(scored)[2]
        raise PresetNotFoundError(
            f"No filament preset matching {query or filament_id!r} for {machine.name}. "
            "Run `bambu-easy --list-filaments` to see what is available."
        )

    def filament_families(self, machine: Machine) -> list[str]:
        return sorted({family(n) for n in self.filament_presets(machine.name)})


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9+]+", "", text.lower())


# Keys that describe a preset file rather than a print setting. Never copied from an included template.
_PRESET_META_KEYS = frozenset({"name", "inherits", "include", "instantiation", "from", "type",
                               "setting_id", "description", "filament_id", "version"})


def _names(value) -> list[str]:
    """Studio stores names as either a single string or a list."""
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str) and v]
    return []
