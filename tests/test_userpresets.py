import json
from pathlib import Path

import pytest

from bambu_easy.config import Config
from bambu_easy.studio import StudioInstall
from bambu_easy.userpresets import (SUFFIX, active_user_dir, install_override_presets, installed_override_presets,
                                    override_preset_name)


@pytest.fixture
def studio(tmp_path):
    data = tmp_path / "BambuStudio"
    (data / "user" / "111").mkdir(parents=True)
    (data / "user" / "default").mkdir(parents=True)
    (data / "BambuStudio.conf").write_text(json.dumps({"app": {"preset_folder": "111"}}))
    return StudioInstall(cli_path=Path("unused"), data_dir=data)


def config():
    return Config(filament_overrides={
        "PLA Matte": {"nozzle_temperature": 230, "textured_plate_temp": 65, "not_a_setting": 1},
        "*": {"nozzle_temperature": 200},       # a wildcard cannot be turned into one preset
        "Unobtainium": {"nozzle_temperature": 300},
    })


def test_the_account_folder_comes_from_studios_own_config(studio):
    assert active_user_dir(studio) == studio.data_dir / "user" / "111"


def test_override_presets_inherit_the_system_preset_and_keep_its_array_shape(studio, store):
    report = install_override_presets(studio, store, config(), "Bambu Lab P2S")
    name = override_preset_name("Bambu PLA Matte @BBL P2S")
    assert report.installed == [name] and name.endswith(SUFFIX)

    body = json.loads((report.target / f"{name}.json").read_text())
    assert body["inherits"] == "Bambu PLA Matte @BBL P2S" and body["from"] == "User"
    assert body["nozzle_temperature"] == ["230", "230", "230"]    # the base preset has 3 entries
    assert body["textured_plate_temp"] == ["65"]
    assert body["compatible_printers"] == ["Bambu Lab P2S 0.4 nozzle"]
    assert any("not_a_setting" in w for w in report.warnings)
    info = (report.target / f"{name}.info").read_text()
    assert "user_id = 111" in info and "setting_id = GFUS" in info
    assert installed_override_presets(studio) == {name}


def test_existing_presets_are_not_overwritten_unless_asked(studio, store):
    first = install_override_presets(studio, store, config(), "Bambu Lab P2S")
    target = first.target / f"{first.installed[0]}.json"
    target.write_text(json.dumps({"hand": "edited"}))

    again = install_override_presets(studio, store, config(), "Bambu Lab P2S")
    assert again.installed == [] and again.unchanged == first.installed
    assert json.loads(target.read_text()) == {"hand": "edited"}

    forced = install_override_presets(studio, store, config(), "Bambu Lab P2S", overwrite=True)
    assert forced.installed == first.installed
    assert json.loads(target.read_text())["inherits"] == "Bambu PLA Matte @BBL P2S"


def test_a_missing_user_folder_is_reported_not_created(tmp_path, store):
    data = tmp_path / "BambuStudio"
    data.mkdir()
    report = install_override_presets(StudioInstall(cli_path=Path("unused"), data_dir=data), store, config(),
                                      "Bambu Lab P2S")
    assert report.installed == [] and report.warnings and not (data / "user").exists()
