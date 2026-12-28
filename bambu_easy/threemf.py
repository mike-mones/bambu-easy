"""Small helpers for reading and rewriting the parts of a 3MF that bambu-easy touches."""
from __future__ import annotations

import json
import os
import re
import tempfile
import zipfile
from pathlib import Path

CONFIG_MEMBER = "Metadata/project_settings.config"
MODEL_SETTINGS_MEMBER = "Metadata/model_settings.config"
ROOT_MODEL_MEMBER = "3D/3dmodel.model"


class ThreeMFError(Exception):
    """The file is not a usable Bambu Studio 3MF project."""


def read_project_settings(path: str | os.PathLike) -> dict:
    try:
        with zipfile.ZipFile(path) as zf:
            return json.loads(zf.read(CONFIG_MEMBER))
    except KeyError:
        raise ThreeMFError(f"{path} has no {CONFIG_MEMBER}. Open it in Bambu Studio and save it once.") from None
    except (zipfile.BadZipFile, json.JSONDecodeError) as exc:
        raise ThreeMFError(f"{path} is not a readable 3MF project: {exc}") from exc


def rewrite_members(src: str | os.PathLike, dst: str | os.PathLike,
                    replacements: dict[str, bytes]) -> None:
    """Copy a zip, swapping the named members. Writes to a temp file first."""
    dst = Path(dst)
    fd, tmp = tempfile.mkstemp(suffix=".3mf", dir=str(dst.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = replacements.get(item.filename)
                zout.writestr(item, zin.read(item.filename) if data is None else data)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def write_project_settings(src: str | os.PathLike, dst: str | os.PathLike, settings: dict) -> None:
    payload = json.dumps(settings, indent=4, ensure_ascii=False).encode("utf-8")
    rewrite_members(src, dst, {CONFIG_MEMBER: payload})


def plate_count(path: str | os.PathLike) -> int:
    """Number of plates declared in the project (0 when it has no plate metadata)."""
    with zipfile.ZipFile(path) as zf:
        if MODEL_SETTINGS_MEMBER not in zf.namelist():
            return 0
        text = zf.read(MODEL_SETTINGS_MEMBER).decode("utf-8", "ignore")
    return len(re.findall(r"<plate>", text))


def build_item_count(path: str | os.PathLike) -> int:
    with zipfile.ZipFile(path) as zf:
        if ROOT_MODEL_MEMBER not in zf.namelist():
            return 0
        text = zf.read(ROOT_MODEL_MEMBER).decode("utf-8", "ignore")
    return len(re.findall(r"<item\b", text))
