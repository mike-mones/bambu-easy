import pytest

from bambu_easy.filaments import map_source_filament, pick_spool, preset_for_spool
from bambu_easy.printer import (PrinterError, Spool, dual_nozzle_model_from_serial, model_from_serial,
                                parse_report)
from bambu_easy.presets import PresetNotFoundError


def spool(slot, name, filament_id, remain, material="PLA"):
    return Spool(slot=slot, material=material, name=name, filament_id=filament_id, color="#FFFFFF", remain=remain)


@pytest.fixture
def p2s(store):
    return store.machine_for("Bambu Lab P2S", "0.4")


def test_source_filament_is_found_by_id_even_when_the_name_was_customised(store, p2s):
    assert map_source_filament(store, p2s, name="My Special Matte", filament_id="GFA01") == "Bambu PLA Matte @BBL P2S"


def test_renamed_user_presets_are_found_by_dropping_leading_words(store, p2s):
    assert map_source_filament(store, p2s, name="My PLA Matte @BBL P2S (0.4 nozzle)") == "Bambu PLA Matte @BBL P2S"


def test_unknown_filaments_fall_back_to_the_generic_preset_for_the_material(store, p2s):
    assert map_source_filament(store, p2s, name="Weird Brand Rainbow", material="PLA") == "Generic PLA @BBL P2S"


@pytest.mark.parametrize("name, fid, material", [
    ("Other brand", "", "ABS"),
    ("Other Matte", "", "PETG"),
    ("PLA Basic", "GFA00", "ABS"),
    ("", "", ""),
])
def test_automatic_selection_never_substitutes_another_material(store, p2s, name, fid, material):
    with pytest.raises(PresetNotFoundError, match="--list-filaments"):
        map_source_filament(store, p2s, name=name, filament_id=fid, material=material)


def test_fuller_unsupported_spool_does_not_get_a_pla_profile(store, p2s):
    unknown = spool("A1", "Other", "", 100, material="ABS")
    supported = spool("A2", "PLA Basic", "GFA00", 30)
    assert pick_spool(store, p2s, [unknown, supported])[0] == supported
    assert pick_spool(store, p2s, [unknown, supported], slot_hint="A1") is None


def test_a_printer_with_no_matching_filament_gets_a_clear_error(store):
    a1 = store.machine_for("Bambu Lab A1", "0.4")   # the fake tree has no A1 filaments
    with pytest.raises(PresetNotFoundError, match="Bambu Lab A1 0.4 nozzle"):
        map_source_filament(store, a1, name="Weird Brand Rainbow", material="PLA")


def test_spool_selection_prefers_the_slot_asked_for_then_the_fullest(store, p2s):
    spools = [spool("A1", "PLA Silk+", "GFA06", 33), spool("A2", "PLA Matte", "GFA01", 82),
              spool("A3", "", "", -1, material=""), spool("A4", "PLA Basic", "GFA00", 100)]
    chosen, preset = pick_spool(store, p2s, spools)
    assert (chosen.slot, preset) == ("A4", "Bambu PLA Basic @BBL P2S")
    chosen, preset = pick_spool(store, p2s, spools, slot_hint="a1")
    assert (chosen.slot, preset) == ("A1", "Bambu PLA Silk+ @BBL P2S")
    assert pick_spool(store, p2s, spools, slot_hint="A3") is None   # empty slot
    assert preset_for_spool(store, p2s, spools[1]) == "Bambu PLA Matte @BBL P2S"


def test_serial_prefix_identifies_the_model_and_flags_dual_toolhead_printers():
    assert model_from_serial("22E000000000000") == "Bambu Lab P2S"
    assert model_from_serial("01p00a000000000") == "Bambu Lab P1S"
    assert model_from_serial("") is None and model_from_serial("ZZZ123") is None
    assert dual_nozzle_model_from_serial("094000000000000") == "Bambu Lab H2D"
    assert dual_nozzle_model_from_serial("22E000000000000") is None


def test_status_report_is_parsed_into_nozzle_and_spools():
    payload = {"print": {"nozzle_diameter": "0.4", "nozzle_type": "HS01", "ams": {"ams": [
        {"id": "0", "tray": [
            {"id": "0", "tray_type": "PLA", "tray_sub_brands": "PLA Silk+", "tray_info_idx": "GFA06",
             "tray_color": "F95D73FF", "remain": 33},
            {"id": "1"},
        ]},
        {"id": "1", "tray": [{"id": "3", "tray_type": "PETG", "tray_info_idx": "GFG02", "remain": "bad"}]},
    ]}}}
    status = parse_report(payload)
    assert (status.nozzle, status.nozzle_type) == ("0.4", "HS01")
    assert [s.slot for s in status.spools] == ["A1", "A2", "B4"]
    first, empty, last = status.spools
    assert (first.name, first.filament_id, first.color, first.remain, first.loaded) == \
           ("PLA Silk+", "GFA06", "#F95D73", 33, True)
    assert not empty.loaded and empty.remain == -1
    assert last.remain == -1 and last.material == "PETG"


def test_printer_error_carries_a_machine_readable_kind():
    error = PrinterError("auth", "The access code was rejected")
    assert error.kind == "auth" and "rejected" in str(error)
