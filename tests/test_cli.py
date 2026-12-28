from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bambu_easy import cli, setup_wizard
from bambu_easy.config import Config, PrinterConfig, load_config
from bambu_easy.printer import PrinterStatus, Spool


@pytest.fixture
def saved_printer(monkeypatch, store, isolated_config):
    config = Config(printer=PrinterConfig(model="Bambu Lab P2S", ip="192.0.2.1", serial="22E000000000000",
                                          access_code="X" * 8))
    monkeypatch.setattr(cli, "load_config", lambda: config)
    monkeypatch.setattr(cli, "_open_studio", lambda: (None, store))
    return config


@pytest.mark.parametrize("ip, serial, keep", [
    ("", "", True),
    ("192.0.2.2", "", False),
    ("", "22E000000000001", False),
])
def test_setup_hides_saved_code_and_only_reuses_it_for_the_same_device(
        saved_printer, fake_system_root, monkeypatch, capsys, ip, serial, keep):
    studio = SimpleNamespace(system_root=fake_system_root, cli_path="studio", version="test")
    monkeypatch.setattr(setup_wizard, "find_studio", lambda: studio)
    monkeypatch.setattr(cli, "cmd_doctor", lambda config: 0)
    prompts = []
    answers = iter(["n", "y", ip, serial])
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or next(answers))
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    hidden = Mock(side_effect=["", "Y" * 8])
    monkeypatch.setattr("getpass.getpass", hidden)
    old = saved_printer.printer.access_code
    assert setup_wizard.run_setup(saved_printer) == 0
    assert old not in "".join(prompts) + str(hidden.call_args_list) + capsys.readouterr().out
    assert hidden.call_count == (1 if keep else 2)
    assert load_config().printer.access_code == (old if keep else "Y" * 8)


@pytest.mark.parametrize("target, expected_slot", [("A1", None), ("p2s", "A1")])
def test_live_nozzle_and_ams_belong_only_to_the_saved_target(
        saved_printer, monkeypatch, make_3mf, target, expected_slot):
    source = make_3mf(settings={"nozzle_diameter": ["0.4"]})
    spool = Spool("A1", "PLA", "PLA Matte", "GFA01", "#FFFFFF", 75)
    poll = Mock(return_value=(PrinterStatus("0.4" if expected_slot else "0.6", None, [spool]), None))
    monkeypatch.setattr(cli, "poll_printer", poll)
    prepare = Mock(return_value=SimpleNamespace(process=None, filaments=[], notes=[], slice_ok=None))
    monkeypatch.setattr(cli, "prepare_3mf", prepare)

    assert cli.main([str(source), "--no-open", "-p", target]) == 0
    assert poll.called == bool(expected_slot)
    selected = prepare.call_args.kwargs["spool"]
    assert (selected[0].slot if selected else None) == expected_slot


@pytest.mark.parametrize("target, slots, flags", [
    ("A1", 1, []), ("P2S", 1, []), ("P2S", 2, []), ("P2S", 1, ["-f", "PLA Basic"]),
])
def test_explicit_slot_must_be_usable(saved_printer, monkeypatch, make_3mf, capsys, target, slots, flags):
    source = make_3mf(settings={"filament_settings_id": ["PLA"] * slots})
    poll = Mock(return_value=(None, "offline"))
    monkeypatch.setattr(cli, "poll_printer", poll)
    monkeypatch.setattr(cli, "prepare_3mf", lambda *a, **kw: pytest.fail("ignored --slot"))
    assert cli.main([str(source), "--no-open", "-p", target, "--slot", "A2", *flags]) == 2
    assert "--slot" in capsys.readouterr().err
    assert poll.called == (target == "P2S" and slots == 1 and not flags)


def test_self_test_selects_an_installed_printer_without_requiring_a_p2s(store, isolated_config, monkeypatch):
    machines = [m for m in store.machines() if m.model == "Bambu Lab A1 mini"]
    monkeypatch.setattr(store, "machines", lambda: machines)
    monkeypatch.setattr(cli, "_open_studio", lambda: (None, store))
    prepare = Mock(return_value=SimpleNamespace(filaments=[], slice_ok=True, slice_message="OK"))
    monkeypatch.setattr(cli, "prepare_3mf", prepare)

    assert cli.main(["--self-test"]) == 0
    assert prepare.call_args.args[4].model == "Bambu Lab A1 mini"
