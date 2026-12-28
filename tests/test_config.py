import json
import os
import stat
import sys

import pytest

from bambu_easy.config import (Config, ConfigError, PrinterConfig, config_dir, config_path, load_config,
                               save_config)


def test_config_lives_in_a_per_user_folder_that_can_be_redirected(isolated_config):
    assert config_dir() == isolated_config
    assert config_path() == isolated_config / "config.json"


def test_missing_config_is_empty_rather_than_an_error(isolated_config):
    cfg = load_config()
    assert cfg.printer is None and cfg.filament_overrides == {} and not cfg.legacy


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_save_and_reload_round_trip_keeps_the_access_code_private(isolated_config):
    cfg = Config(printer=PrinterConfig(model="Bambu Lab P2S", ip="192.168.1.50", access_code="abcd1234",
                                       serial="22E000000000000"),
                 defaults={"bed_type": "Textured PEI Plate"},
                 filament_overrides={"PLA Matte": {"nozzle_temperature": 230}})
    path = save_config(cfg)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600

    again = load_config()
    assert again.printer == cfg.printer
    assert again.printer.can_connect
    assert again.defaults == {"bed_type": "Textured PEI Plate"}
    assert again.filament_overrides == {"PLA Matte": {"nozzle_temperature": 230}}
    assert not again.legacy


def test_a_printer_without_network_details_cannot_connect(isolated_config):
    assert not PrinterConfig(model="Bambu Lab A1").can_connect


def test_old_printer_config_json_is_still_read_and_flagged(tmp_path, monkeypatch):
    monkeypatch.setenv("BAMBU_EASY_CONFIG_DIR", str(tmp_path / "new"))
    old = tmp_path / "printer_config.json"
    old.write_text(json.dumps({"ip": "10.0.0.9", "access_code": "12345678", "serial": "01P000000000000"}))
    monkeypatch.setattr("bambu_easy.config._legacy_candidates", lambda: [old])
    cfg = load_config()
    assert cfg.legacy and cfg.printer.ip == "10.0.0.9" and cfg.printer.can_connect

    # Saving moves it into the per-user config instead of rewriting the old file.
    saved = save_config(cfg)
    assert saved == tmp_path / "new" / "config.json"
    assert json.loads(old.read_text())["ip"] == "10.0.0.9"
    assert "legacy" not in saved.read_text()


@pytest.mark.parametrize("body, message", [
    ('{"filament_overrides": []}', "'filament_overrides' must be an object"),
    ('{"filament_overrides": {"PLA": 5}}', r"filament_overrides\['PLA'\] must be an object"),
    ('["not", "an", "object"]', "must contain a JSON object"),
    ("{broken", "could not be read"),
])
def test_bad_config_files_get_a_message_that_names_the_problem(isolated_config, body, message):
    isolated_config.mkdir(parents=True)
    (isolated_config / "config.json").write_text(body)
    with pytest.raises(ConfigError, match=message):
        load_config()
