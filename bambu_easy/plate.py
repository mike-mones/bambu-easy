"""Keep objects on the printer's bed.

``fit_plates_to_bed`` moves every plate's objects when a project changes to a printer
with a different bed, following Bambu Studio's plate grid.

``ensure_on_plate`` handles bare-geometry or web-tool 3MFs (no printer arrangement)
that land off the plate. Studio then refuses to slice with rc=-50 ("no object fully
inside the plate"). It shifts the whole group to the bed centre, and only runs for
projects with at most one plate, because a multi-plate project legitimately places
plates N+1.. outside the first plate's bounds.
"""
from __future__ import annotations

import math
import re
import zipfile

from .threemf import MODEL_SETTINGS_MEMBER, ROOT_MODEL_MEMBER, plate_count, rewrite_members

_VERTEX_RE = re.compile(r'<vertex x="([-\d.eE+]+)" y="([-\d.eE+]+)" z="([-\d.eE+]+)"')
_DEFAULT_BED = (256.0, 256.0)


def bed_size_from_settings(settings: dict) -> tuple[float, float]:
    """Read the bed extents from ``printable_area`` (a list of 'XxY' corner strings)."""
    xs, ys = [], []
    for point in settings.get("printable_area", []) or []:
        try:
            x, y = str(point).lower().split("x")
            xs.append(float(x))
            ys.append(float(y))
        except ValueError:
            continue
    if not xs or not ys:
        return _DEFAULT_BED
    return max(xs) - min(xs), max(ys) - min(ys)


def _xy_bounds(xml: str):
    verts = [(float(a), float(b)) for a, b, _ in _VERTEX_RE.findall(xml)]
    if not verts:
        return None
    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    return min(xs), min(ys), max(xs), max(ys)


def _apply_affine_xy(bounds, nums):
    """Map an XY bbox through a 3MF transform (m00 m01 m02 m10 m11 m12 m20 m21 m22 m30 m31 m32)."""
    minx, miny, maxx, maxy = bounds
    m00, m10, m30 = nums[0], nums[3], nums[9]
    m01, m11, m31 = nums[1], nums[4], nums[10]
    corners = [(minx, miny), (minx, maxy), (maxx, miny), (maxx, maxy)]
    wx = [m00 * x + m10 * y + m30 for x, y in corners]
    wy = [m01 * x + m11 * y + m31 for x, y in corners]
    return min(wx), min(wy), max(wx), max(wy)


def _object_bounds(zf: zipfile.ZipFile, model: str) -> dict[str, tuple]:
    """Local XY bounds for each root object, following component references."""
    names = set(zf.namelist())
    found: dict[str, tuple] = {}
    for obj in re.finditer(r'<object\s+id="(\d+)"[^>]*>(.*?)</object>', model, re.S):
        oid, body = obj.group(1), obj.group(2)
        inline = _xy_bounds(body)
        if inline is not None:
            found[oid] = inline
            continue
        comp = re.search(r"<component\b([^>]*)/?>", body)
        if not comp:
            continue
        attrs = comp.group(1)
        path = re.search(r'p:path="([^"]+)"', attrs)
        sub = re.search(r'objectid="(\d+)"', attrs)
        trans = re.search(r'transform="([^"]+)"', attrs)
        if not path or not sub:
            continue
        member = path.group(1).lstrip("/")
        if member not in names:
            continue
        sub_xml = zf.read(member).decode("utf-8", "ignore")
        inner = re.search(rf'<object\s+id="{sub.group(1)}"[^>]*>(.*?)</object>', sub_xml, re.S)
        bounds = _xy_bounds(inner.group(1)) if inner else None
        if bounds is None:
            continue
        if trans:
            bounds = _apply_affine_xy(bounds, [float(n) for n in trans.group(1).split()])
        found[oid] = bounds
    return found


_PLATE_GAP = 1.2          # Studio lays plates out on a grid spaced 1.2 bed widths apart (PartPlate.cpp)
_EXCLUDE_MARGIN = 10.0    # DOWNWARD_CHECK_MARGIN in BambuStudio.hpp


def _exclude_size(settings: dict) -> tuple[float, float]:
    """Width and depth of the bed's no-print corner (``bed_exclude_area``), or zero."""
    points = []
    for point in settings.get("bed_exclude_area", []) or []:
        try:
            x, y = str(point).lower().split("x")
            points.append((float(x), float(y)))
        except ValueError:
            continue
    if len(points) < 4:
        return 0.0, 0.0
    return points[2][0] - points[0][0], points[2][1] - points[0][1]


def _height(settings: dict) -> float:
    try:
        return float(settings.get("printable_height") or 0)
    except (TypeError, ValueError):
        return 0.0


def plate_columns(count: int) -> int:
    """Columns in Studio's plate grid: the square root of the plate count, rounded up."""
    cols = math.isqrt(max(count, 1))
    return cols if cols * cols >= count else cols + 1


def plate_origin(index: int, cols: int, width: float, depth: float) -> tuple[float, float]:
    return (index % cols) * width * _PLATE_GAP, -(index // cols) * depth * _PLATE_GAP


def _item_plates(model_settings: str) -> dict[tuple[str, int], int]:
    """Map (object id, instance number) to a 0-based plate index."""
    found: dict[tuple[str, int], int] = {}
    for body in re.findall(r"<plate>(.*?)</plate>", model_settings, re.S):
        pid = re.search(r'key="plater_id"\s+value="(\d+)"', body)
        if not pid:
            continue
        for inst in re.findall(r"<model_instance>(.*?)</model_instance>", body, re.S):
            oid = re.search(r'key="object_id"\s+value="(\d+)"', inst)
            iid = re.search(r'key="instance_id"\s+value="(\d+)"', inst)
            if oid and iid:
                found[(oid.group(1), int(iid.group(1)))] = int(pid.group(1)) - 1
    return found


def _bed_change(old: dict, new: dict) -> str:
    """Studio's command-line rule for a printer switch: 'grow', 'shrink' or 'same'."""
    ow, od = bed_size_from_settings(old)
    nw, nd = bed_size_from_settings(new)
    if ow > nw or od > nd or _height(old) > _height(new):
        return "shrink"
    if ow < nw or od < nd:
        return "grow"
    exclude = new.get("bed_exclude_area") or []
    if exclude and exclude != (old.get("bed_exclude_area") or []):
        return "shrink"
    return "same"


def _fits(bounds, width: float, depth: float, exclude: tuple[float, float]) -> bool:
    minx, miny, maxx, maxy = bounds
    if minx < 0 or miny < 0 or maxx > width or maxy > depth:
        return False
    ew, ed = exclude
    return not (ew > 0 and ed > 0 and minx < ew and miny < ed)


def _shrink_centre(size: tuple[float, float], width: float, depth: float,
                   exclude: tuple[float, float]) -> tuple[float, float]:
    """Where Studio centres a plate's objects on a smaller bed or one with a no-print corner."""
    ew, ed = exclude
    cx, cy = (width + ew) / 2, (depth + ed) / 2
    if ew > 0:
        if size[0] > width - ew:
            cx = width / 2
        elif size[0] <= width - ew - _EXCLUDE_MARGIN:
            cx -= _EXCLUDE_MARGIN / 2
    if ed > 0:
        if size[1] > depth - ed:
            cy = depth / 2
        elif size[1] <= depth - ed - _EXCLUDE_MARGIN:
            cy -= _EXCLUDE_MARGIN / 2
    return cx, cy


def _tower_box(settings: dict, plate: int):
    """A generous plate-relative footprint for the plate's prime tower, or None when it has none.

    Studio's exact size depends on purge volumes, so this uses a square of the tower width plus
    its brim. It only decides how much room the plate needs, never where the tower prints.
    """
    if str(settings.get("enable_prime_tower")) != "1" or len(settings.get("filament_colour") or []) < 2:
        return None
    xs, ys = settings.get("wipe_tower_x"), settings.get("wipe_tower_y")
    if not isinstance(xs, list) or not isinstance(ys, list) or plate >= len(xs) or plate >= len(ys):
        return None
    try:
        x, y = float(xs[plate]), float(ys[plate])
        size = float(settings.get("prime_tower_width") or 35)
        brim = float(settings.get("prime_tower_brim_width") or 3)
    except (TypeError, ValueError):
        return None
    brim = brim if brim >= 0 else 3.0
    return x - brim, y - brim, x + size + brim, y + size + brim


def fit_plates_to_bed(path: str, old: dict, settings: dict) -> list[str]:
    """Move each plate's objects onto a new printer's bed, the way Studio does on a printer switch.

    Studio places plate N at a grid position that depends on the bed size, so a project
    moved to a different bed has every plate after the first in the wrong place. A bigger
    bed gets each plate centred on the new bed, which is what Studio's command line does.
    On a smaller bed, or one with a no-print corner, a plate that still fits is left where
    the designer put it, and one that does not is centred with Studio's formula. Prime tower
    positions (stored per plate, relative to the plate) move with their objects.
    ``settings`` is updated in place. Returns notes describing what moved.
    """
    mode = _bed_change(old, settings)
    if mode == "same":
        return []
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        if ROOT_MODEL_MEMBER not in names or MODEL_SETTINGS_MEMBER not in names:
            return []
        model = zf.read(ROOT_MODEL_MEMBER).decode("utf-8", "ignore")
        plates_of = _item_plates(zf.read(MODEL_SETTINGS_MEMBER).decode("utf-8", "ignore"))
        local = _object_bounds(zf, model)
    count = plate_count(path)
    if count < 1 or not plates_of:
        return []

    ow, od = bed_size_from_settings(old)
    nw, nd = bed_size_from_settings(settings)
    exclude = _exclude_size(settings)
    cols = plate_columns(count)

    seen: dict[str, int] = {}
    by_plate: dict[int, list] = {}
    for item in re.finditer(r'(<item\b[^>]*\btransform=")([^"]+)("[^>]*/>)', model):
        oid = re.search(r'objectid="(\d+)"', item.group(0))
        if not oid:
            continue
        instance = seen.get(oid.group(1), 0)
        seen[oid.group(1)] = instance + 1
        plate = plates_of.get((oid.group(1), instance))
        if plate is None:
            continue
        by_plate.setdefault(plate, []).append((item, [float(n) for n in item.group(2).split()], oid.group(1)))

    recentred: list[int] = []
    offsets: dict[int, tuple[float, float]] = {}
    edits: list[tuple[re.Match, list[float]]] = []
    for plate, items in sorted(by_plate.items()):
        old_x, old_y = plate_origin(plate, cols, ow, od)
        new_x, new_y = plate_origin(plate, cols, nw, nd)
        if mode == "grow":
            dx = new_x + nw / 2 - (old_x + ow / 2)
            dy = new_y + nd / 2 - (old_y + od / 2)
        else:
            boxes = [_apply_affine_xy(local[o], nums) for _, nums, o in items if o in local]
            if not boxes:
                continue
            tower = _tower_box(settings, plate)
            if tower:
                boxes.append((tower[0] + old_x, tower[1] + old_y, tower[2] + old_x, tower[3] + old_y))
            world = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                     max(b[2] for b in boxes), max(b[3] for b in boxes))
            relative = (world[0] - old_x, world[1] - old_y, world[2] - old_x, world[3] - old_y)
            if _fits(relative, nw, nd, exclude):
                dx, dy = new_x - old_x, new_y - old_y
            else:
                cx, cy = _shrink_centre((world[2] - world[0], world[3] - world[1]), nw, nd, exclude)
                dx = new_x + cx - (world[0] + world[2]) / 2
                dy = new_y + cy - (world[1] + world[3]) / 2
                recentred.append(plate + 1)
        offsets[plate] = (dx - (new_x - old_x), dy - (new_y - old_y))
        for item, nums, _ in items:
            nums[9] += dx
            nums[10] += dy
            edits.append((item, nums))

    for item, nums in sorted(edits, key=lambda e: e[0].start(), reverse=True):
        replacement = item.group(1) + " ".join(f"{n:g}" for n in nums) + item.group(3)
        model = model[:item.start()] + replacement + model[item.end():]
    _shift_prime_towers(settings, offsets, nw, nd)
    rewrite_members(path, path, {ROOT_MODEL_MEMBER: model.encode("utf-8")})
    if mode == "grow" and edits:
        return [f"Centred the objects on the larger {nw:g} x {nd:g} mm bed"]
    if not recentred:
        return []
    if len(recentred) == count > 1:
        return ["Re-centred every plate to fit the smaller bed"]
    label = "plate" if len(recentred) == 1 else "plates"
    return [f"Re-centred {label} {', '.join(map(str, recentred))} to fit the smaller bed"]


def _shift_prime_towers(settings: dict, offsets: dict[int, tuple[float, float]],
                        width: float, depth: float) -> None:
    xs, ys = settings.get("wipe_tower_x"), settings.get("wipe_tower_y")
    if not isinstance(xs, list) or not isinstance(ys, list):
        return
    try:
        size = float(settings.get("prime_tower_width") or 0)
    except (TypeError, ValueError):
        size = 0.0
    for plate, (dx, dy) in offsets.items():
        if plate >= len(xs) or plate >= len(ys):
            continue
        try:
            x, y = float(xs[plate]) + dx, float(ys[plate]) + dy
        except (TypeError, ValueError):
            continue
        x = min(max(x, 0.0), max(width - size, 0.0))
        y = min(max(y, 0.0), max(depth - size, 0.0))
        xs[plate], ys[plate] = f"{x:g}", f"{y:g}"


def ensure_on_plate(path: str, settings: dict) -> tuple[int, str]:
    """Centre an off-plate single-plate project. Returns (items_moved, message)."""
    if plate_count(path) > 1:
        return 0, "multi-plate project left as-is"
    bed_w, bed_h = bed_size_from_settings(settings)

    with zipfile.ZipFile(path) as zf:
        if ROOT_MODEL_MEMBER not in zf.namelist():
            return 0, "no 3dmodel.model"
        model = zf.read(ROOT_MODEL_MEMBER).decode("utf-8", "ignore")
        local = _object_bounds(zf, model)

    items = list(re.finditer(r'(<item\b[^>]*\btransform=")([^"]+)("[^>]*/>)', model))
    if not items:
        return 0, "no build items"

    world = None
    parsed = []
    for item in items:
        nums = [float(n) for n in item.group(2).split()]
        oid = re.search(r'objectid="(\d+)"', item.group(0))
        bounds = local.get(oid.group(1)) if oid else None
        parsed.append((item, nums))
        if bounds is None:
            continue
        wb = _apply_affine_xy(bounds, nums)
        world = list(wb) if world is None else [min(world[0], wb[0]), min(world[1], wb[1]),
                                                max(world[2], wb[2]), max(world[3], wb[3])]
    if world is None:
        return 0, "could not resolve object bounds"

    minx, miny, maxx, maxy = world
    if minx >= 0 and miny >= 0 and maxx <= bed_w and maxy <= bed_h:
        return 0, "already on plate"

    dx = bed_w / 2 - (minx + maxx) / 2
    dy = bed_h / 2 - (miny + maxy) / 2
    for item, nums in parsed:
        nums[9] += dx
        nums[10] += dy
        replacement = item.group(1) + " ".join(f"{n:g}" for n in nums) + item.group(3)
        model = model.replace(item.group(0), replacement, 1)
    rewrite_members(path, path, {ROOT_MODEL_MEMBER: model.encode("utf-8")})
    return len(parsed), f"centred (shifted {dx:+.1f}, {dy:+.1f}mm)"
