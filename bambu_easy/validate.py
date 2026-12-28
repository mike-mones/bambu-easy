"""Check a prepared project: setting values we touched, and a real headless slice."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .studio import StudioInstall

VALID_SPARSE_INFILL_PATTERNS = frozenset({
    "concentric", "zig-zag", "crosshatch", "rectilinear", "monotonicline", "grid", "triangles",
    "tri-hexagon", "stars", "cubic", "adaptivecubic", "octagramspiral", "hilbertcurve",
    "archimedeanchords", "honeycomb", "gyroid", "lightning", "supportcubic", "alignedrectilinear",
})
# Studio rejects grid/gyroid and friends at 100% density.
SOLID_COMPATIBLE_SPARSE_PATTERNS = frozenset({
    "zig-zag", "concentric", "rectilinear", "monotonicline", "alignedrectilinear",
})
VALID_SURFACE_PATTERNS = frozenset({
    "monotonic", "monotonicline", "concentric", "rectilinear", "alignedrectilinear",
    "hilbertcurve", "archimedeanchords", "octagramspiral",
})
VALID_IRONING_TYPES = frozenset({"no ironing", "top", "topmost", "all"})
VALID_SEAM_POSITIONS = frozenset({"aligned", "random", "nearest", "back"})

_ENUMS = {
    "sparse_infill_pattern": VALID_SPARSE_INFILL_PATTERNS,
    "top_surface_pattern": VALID_SURFACE_PATTERNS,
    "bottom_surface_pattern": VALID_SURFACE_PATTERNS,
    "ironing_type": VALID_IRONING_TYPES,
    "seam_position": VALID_SEAM_POSITIONS,
}


class ValidationError(Exception):
    """A prepared project failed a check."""


def check_touched_settings(settings: dict, touched) -> list[str]:
    """Check values we wrote ourselves against Studio's known enums.

    Only keys in ``touched`` are checked. Studio's own output is trusted, and the
    slice below is the final judge, so a value Studio added in a newer release is
    never rejected here.
    """
    errors = []
    touched = set(touched)
    for key, allowed in _ENUMS.items():
        value = settings.get(key)
        if key in touched and isinstance(value, str) and value and value not in allowed:
            errors.append(f"{key}={value!r} is not a value Bambu Studio accepts. Valid: {sorted(allowed)}")
    pattern = settings.get("sparse_infill_pattern")
    density = str(settings.get("sparse_infill_density", "")).rstrip("%")
    try:
        full = float(density) >= 100.0
    except ValueError:
        full = False
    if full and pattern and pattern not in SOLID_COMPATIBLE_SPARSE_PATTERNS and \
            touched & {"sparse_infill_pattern", "sparse_infill_density"}:
        errors.append(f"sparse_infill_pattern={pattern!r} does not work at 100% density. "
                      f"Use one of {sorted(SOLID_COMPATIBLE_SPARSE_PATTERNS)}.")
    return errors


@dataclass
class SliceResult:
    ok: bool
    message: str
    plates_sliced: int = 0


def slice_check(studio: StudioInstall, path: str | Path, expected_plates: int = 0,
                timeout: float = 600.0) -> SliceResult:
    """Slice every plate headlessly. Studio itself is the judge of whether the file is valid."""
    out_dir = tempfile.mkdtemp(prefix="bambu_easy_slice_")
    try:
        try:
            proc = subprocess.run(
                [str(studio.cli_path), "--slice", "0", "--outputdir", out_dir, str(path)],
                capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return SliceResult(False, f"slice timed out after {timeout:.0f}s")
        except OSError as exc:
            return SliceResult(False, f"could not run Bambu Studio: {exc}")
        result_file = Path(out_dir) / "result.json"
        if not result_file.is_file():
            tail = " | ".join((proc.stderr or proc.stdout or "").strip().splitlines()[-3:])
            return SliceResult(False, f"Bambu Studio exited without a result (exit {proc.returncode}). {tail}")
        data = json.loads(result_file.read_text(encoding="utf-8"))
        code = data.get("return_code")
        if code != 0:
            return SliceResult(False, f"Bambu Studio rejected the file (rc={code}): {data.get('error_string', '')}")
        sliced = len(data.get("sliced_plates", []) or [])
        if expected_plates and sliced != expected_plates:
            return SliceResult(False, f"only {sliced} of {expected_plates} plates sliced", sliced)
        return SliceResult(True, f"sliced {sliced} plate(s) successfully", sliced)
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)
