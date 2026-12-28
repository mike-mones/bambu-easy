"""Keep a single-plate object on the printer's bed.

Bare-geometry or web-tool 3MFs (no printer arrangement) can land off the plate
after Bambu Studio retargets them. Studio then refuses to slice with rc=-50
("no object fully inside the plate"). We shift the whole group to the bed
centre in that case.

This only runs for projects with at most one plate. A multi-plate project
legitimately places plates N+1.. outside the first plate's bounds, and moving
them would stack every plate's objects on top of each other.
"""
from __future__ import annotations

import re
import zipfile

from .threemf import ROOT_MODEL_MEMBER, plate_count, rewrite_members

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
