import json

import pytest

from bambu_easy.presets import (PresetNotFoundError, PresetStore, UnsupportedPrinterError, family, fmt_nozzle,
                                process_class, process_layer_height)


def test_models_lists_only_single_toolhead_printers(store):
    assert store.models() == ["Bambu Lab A1", "Bambu Lab A1 mini", "Bambu Lab P2S", "Bambu Lab X1 Carbon"]
    assert "Bambu Lab H2D" in store.models(single_toolhead_only=False)


def test_machine_nozzle_is_inherited_from_the_common_base(store):
    machine = store.machine_for("Bambu Lab A1 mini", "0.4")
    assert (machine.name, machine.nozzle, machine.extruders) == ("Bambu Lab A1 mini 0.4 nozzle", "0.4", 1)


def test_machine_for_normalises_nozzle_and_names_the_choices_on_a_miss(store):
    assert store.machine_for("Bambu Lab P2S", "0.60mm").name == "Bambu Lab P2S 0.6 nozzle"
    with pytest.raises(PresetNotFoundError, match=r"no 0\.8mm nozzle.*0\.4, 0\.6mm"):
        store.machine_for("Bambu Lab P2S", "0.8")


@pytest.mark.parametrize("text, expected", [
    ("p2s", "Bambu Lab P2S"),
    ("Bambu Lab P2S", "Bambu Lab P2S"),
    ("X1C", "Bambu Lab X1 Carbon"),
    ("a1m", "Bambu Lab A1 mini"),
    ("a1", "Bambu Lab A1"),   # exact match wins over the longer "A1 mini"
    ("a1 mini", "Bambu Lab A1 mini"),
])
def test_resolve_model_understands_common_spellings(store, text, expected):
    assert store.resolve_model(text) == expected


def test_resolve_model_refuses_dual_toolhead_printers_with_a_specific_error(store):
    with pytest.raises(UnsupportedPrinterError, match="more than one toolhead"):
        store.resolve_model("h2d")
    with pytest.raises(PresetNotFoundError) as unknown:
        store.resolve_model("banana")
    assert not isinstance(unknown.value, UnsupportedPrinterError)


@pytest.mark.parametrize("tier, expected", [
    ("fast", "0.28mm Extra Draft @BBL P2S"),
    ("standard", "0.20mm Standard @BBL P2S"),   # not "0.20mm Strength"
    ("quality", "0.16mm Optimal @BBL P2S"),
    ("premium", "0.12mm Fine @BBL P2S"),
])
def test_select_process_maps_tiers_to_layer_heights(store, tier, expected):
    machine = store.machine_for("Bambu Lab P2S", "0.4")
    assert store.select_process(machine, tier=tier) == expected


def test_select_process_by_layer_height_and_bad_tier(store):
    machine = store.machine_for("Bambu Lab P2S", "0.4")
    assert store.select_process(machine, layer_height=0.08) == "0.08mm Extra Fine @BBL P2S"
    with pytest.raises(ValueError, match="Unknown quality tier"):
        store.select_process(machine, tier="ludicrous")


def test_select_filament_by_ams_id_uses_the_inherited_filament_id(store):
    machine = store.machine_for("Bambu Lab P2S", "0.4")
    assert store.select_filament(machine, filament_id="GFA01") == "Bambu PLA Matte @BBL P2S"
    assert store.select_filament(machine, filament_id="GFL99") == "Generic PLA @BBL P2S"


def test_select_filament_by_name(store):
    machine = store.machine_for("Bambu Lab P2S", "0.4")
    assert store.select_filament(machine, query="pla matte") == "Bambu PLA Matte @BBL P2S"
    assert store.select_filament(machine, query="PETG HF") == "Bambu PETG HF @BBL P2S"
    assert store.select_filament(machine, query="Silk+") == "Bambu PLA Silk+ @BBL P2S"
    with pytest.raises(PresetNotFoundError, match="--list-filaments"):
        store.select_filament(machine, query="unobtainium")


def test_exact_filament_match_does_not_accept_partial_names(store):
    machine = store.machine_for("Bambu Lab P2S", "0.4")
    assert store.select_filament(machine, query="Matte") == "Bambu PLA Matte @BBL P2S"
    with pytest.raises(PresetNotFoundError):
        store.select_filament(machine, query="Matte", exact=True)


def test_helper_parsers():
    assert fmt_nozzle("0.40") == fmt_nozzle("0.4mm") == fmt_nozzle(0.4) == "0.4"
    assert family("Bambu PLA Matte @BBL P2S 0.2 nozzle") == "Bambu PLA Matte"
    assert process_layer_height("0.16mm Optimal @BBL P2S") == 0.16
    assert process_layer_height("fdm_process_common") is None
    assert process_class("0.20mm Standard @BBL P2S") == "standard"


def test_resolve_applies_parent_then_includes_then_own_keys_like_studio(tmp_path):
    folder = tmp_path / "machine"
    folder.mkdir()
    presets = {
        "base": {"name": "base", "a": "parent", "b": "parent", "c": "parent"},
        "gcode template": {"name": "gcode template", "type": "machine", "b": "include", "c": "include"},
        "leaf": {"name": "leaf", "inherits": "base", "include": "gcode template", "c": "own"},
        "loop": {"name": "loop", "include": ["loop"]},
    }
    for name, data in presets.items():
        (folder / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
    store = PresetStore(tmp_path)

    leaf = store.resolve("machine", "leaf")

    assert (leaf["a"], leaf["b"], leaf["c"]) == ("parent", "include", "own")
    assert leaf["name"] == "leaf" and "type" not in leaf
    with pytest.raises(PresetNotFoundError, match="includes itself"):
        store.resolve("machine", "loop")
