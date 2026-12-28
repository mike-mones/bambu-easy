"""End-to-end checks against a real Bambu Studio. Skipped automatically when it is not installed."""
import pytest

from bambu_easy.cli import main
from bambu_easy.pipeline import prepare_3mf
from bambu_easy.presets import PresetNotFoundError, PresetStore
from bambu_easy.studio import find_studio
from bambu_easy.threemf import read_project_settings

pytestmark = pytest.mark.studio


@pytest.fixture
def real_store(real_studio):
    return PresetStore(real_studio.system_root)


@pytest.mark.parametrize("printer", ["P2S", "P1S", "A1", "A1 mini"])
def test_bundled_file_retargets_and_slices_for_each_printer(real_studio, real_store, squish_3mf, tmp_path, printer):
    try:
        model = real_store.resolve_model(printer)
    except PresetNotFoundError:
        pytest.skip(f"{printer} is not in this Bambu Studio's preset library")
    machine = real_store.machine_for(model, "0.4")
    out = tmp_path / "out.3mf"

    result = prepare_3mf(real_studio, real_store, str(squish_3mf), str(out), machine, filament="PLA Basic")

    assert result.slice_ok is True, result.slice_message
    settings = read_project_settings(out)
    assert settings["printer_model"] == model
    assert settings["filament_settings_id"][0].startswith("Bambu PLA Basic")
    # Studio's command line ignores a preset's ``include`` templates, so a half-applied printer
    # keeps the old bed and loses its real start and filament-change G-code.
    if result.retargeted:
        preset = real_store.resolve("machine", machine.name)
        for key in ("printable_area", "machine_start_gcode", "change_filament_gcode"):
            assert settings[key] == preset[key], key


def test_a_failed_preparation_leaves_nothing_behind(real_studio, real_store, squish_3mf, tmp_path):
    machine = real_store.machine_for(real_store.models()[0], "0.4")
    out = tmp_path / "out.3mf"
    with pytest.raises(PresetNotFoundError):
        prepare_3mf(real_studio, real_store, str(squish_3mf), str(out), machine, filament="Unobtainium 9000")
    assert not out.exists()
    assert list(tmp_path.iterdir()) == []


def test_studio_calls_leave_no_stray_files_in_the_working_directory(real_studio, squish_3mf, tmp_path, monkeypatch):
    # Studio writes a result.json into its working directory, even for --help. It must not land in the
    # folder the user ran the tool from.
    (tmp_path / "in.3mf").write_bytes(squish_3mf.read_bytes())
    monkeypatch.chdir(tmp_path)
    studio = find_studio()
    assert studio.version
    store = PresetStore(studio.system_root)
    machine = store.machine_for(store.resolve_model("P1S"), "0.4")

    result = prepare_3mf(studio, store, "in.3mf", "out.3mf", machine, filament="PLA Basic")

    assert result.slice_ok is True, result.slice_message
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.3mf", "out.3mf"]


def test_cli_self_test_passes(real_studio, isolated_config, capsys):
    assert main(["--self-test"]) == 0
    assert "Self-test passed" in capsys.readouterr().out


def test_cli_refuses_dual_toolhead_printers(real_studio, isolated_config, capsys):
    assert main(["--list-filaments", "-p", "H2D"]) == 2
    assert "more than one toolhead" in capsys.readouterr().err
