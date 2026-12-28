import json
import zipfile
from pathlib import Path

import pytest

from bambu_easy.config import ENV_CONFIG_DIR
from bambu_easy.presets import PresetStore
from bambu_easy.studio import StudioNotFoundError, find_studio

BUNDLED_3MF = Path(__file__).resolve().parent.parent / "bambu_easy" / "data" / "squish_test.3mf"


@pytest.fixture
def squish_3mf() -> Path:
    assert BUNDLED_3MF.exists(), f"missing fixture: {BUNDLED_3MF}"
    return BUNDLED_3MF


@pytest.fixture
def real_studio():
    """A usable Bambu Studio install, or skip the test."""
    try:
        studio = find_studio()
    except StudioNotFoundError:
        pytest.skip("Bambu Studio is not installed")
    if studio.system_root is None:
        pytest.skip("Bambu Studio has no preset library yet")
    return studio


@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    """Point the per-user config at an empty folder and hide any legacy printer_config.json."""
    monkeypatch.setenv(ENV_CONFIG_DIR, str(tmp_path / "config"))
    monkeypatch.setattr("bambu_easy.config._legacy_candidates", lambda: [])
    return tmp_path / "config"


def _write(folder: Path, name: str, data: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def fake_system_root(tmp_path) -> Path:
    """A miniature ``system/BBL`` tree with the same structure as Bambu Studio's."""
    root = tmp_path / "system" / "BBL"
    machine, process, filament = root / "machine", root / "process", root / "filament"

    _write(machine, "fdm_machine_common", {"name": "fdm_machine_common", "instantiation": "false",
                                           "nozzle_diameter": ["0.4"]})
    for model, nozzles in (("Bambu Lab P2S", ("0.4", "0.6")), ("Bambu Lab A1", ("0.4",)),
                           ("Bambu Lab A1 mini", ("0.4",)), ("Bambu Lab X1 Carbon", ("0.4",))):
        for nozzle in nozzles:
            _write(machine, f"{model} {nozzle} nozzle", {
                "name": f"{model} {nozzle} nozzle", "inherits": "fdm_machine_common", "instantiation": "true",
                "printer_model": model, "nozzle_diameter": [nozzle]})
    _write(machine, "Bambu Lab H2D 0.4 nozzle", {
        "name": "Bambu Lab H2D 0.4 nozzle", "instantiation": "true", "printer_model": "Bambu Lab H2D",
        "nozzle_diameter": ["0.4", "0.4"]})

    p2s = ["Bambu Lab P2S 0.4 nozzle"]
    for name in ("0.08mm Extra Fine", "0.12mm Fine", "0.16mm Optimal", "0.20mm Standard", "0.20mm Strength",
                 "0.24mm Draft", "0.28mm Extra Draft"):
        _write(process, f"{name} @BBL P2S", {"name": f"{name} @BBL P2S", "instantiation": "true",
                                              "compatible_printers": p2s})
    _write(process, "fdm_process_common", {"name": "fdm_process_common", "instantiation": "false"})

    for name, fid in (("PLA Basic", "GFA00"), ("PLA Matte", "GFA01"), ("PLA Silk+", "GFA06"),
                      ("PETG HF", "GFG02")):
        _write(filament, f"Bambu {name} @base", {"name": f"Bambu {name} @base", "instantiation": "false",
                                                  "filament_id": fid, "setting_id": f"GFS{fid[3:]}_base",
                                                  "filament_type": ["PETG" if "PETG" in name else "PLA"]})
        _write(filament, f"Bambu {name} @BBL P2S", {
            "name": f"Bambu {name} @BBL P2S", "inherits": f"Bambu {name} @base", "instantiation": "true",
            "compatible_printers": p2s, "nozzle_temperature": ["220", "220", "220"],
            "textured_plate_temp": ["55"]})
    _write(filament, "Generic PLA @base", {"name": "Generic PLA @base", "instantiation": "false",
                                           "filament_id": "GFL99", "filament_type": ["PLA"]})
    _write(filament, "Generic PLA @BBL P2S", {"name": "Generic PLA @BBL P2S", "inherits": "Generic PLA @base",
                                              "instantiation": "true", "compatible_printers": p2s})
    return root


@pytest.fixture
def store(fake_system_root) -> PresetStore:
    return PresetStore(fake_system_root)


@pytest.fixture
def make_3mf(tmp_path):
    """Build a tiny Bambu-style 3MF with the given settings, plate count and object placement."""

    def build(name="proj.3mf", plates=1, settings=None, offset=(0.0, 0.0), size=20.0) -> Path:
        s = size
        mesh = ("<mesh><vertices>"
                + "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>'
                          for x in (0, s) for y in (0, s) for z in (0, s))
                + "</vertices><triangles/></mesh>")
        model = ('<?xml version="1.0"?><model><resources>'
                 f'<object id="1" type="model">{mesh}</object></resources><build>'
                 f'<item objectid="1" transform="1 0 0 0 1 0 0 0 1 {offset[0]} {offset[1]} 0"/>'
                 '</build></model>')
        model_settings = "<config>" + "<plate><metadata key=\"plater_id\" value=\"1\"/></plate>" * plates + "</config>"
        path = tmp_path / name
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("3D/3dmodel.model", model)
            zf.writestr("Metadata/model_settings.config", model_settings)
            zf.writestr("Metadata/project_settings.config", json.dumps(settings or {}))
        return path

    return build
