from bambu_easy.overlay import (SlotInfo, apply_filament_overrides, apply_process_overrides, carry_customs, fit_shape,
                                mark_modified, process_customs, restore_prime_tower, set_filament_colors, set_setting,
                                set_slot_setting)


def slot(family_name, material="PLA"):
    return SlotInfo(preset=f"{family_name} @BBL P2S", family=family_name, material=material)


def test_fit_shape_keeps_the_kind_and_length_studio_produced():
    assert fit_shape(230, ["220", "220", "220"]) == ["230", "230", "230"]
    assert fit_shape(["230", "235"], ["1", "1", "1"]) == ["230", "235", "235"]
    assert fit_shape(["230", "235", "240"], ["1"]) == ["230"]
    assert fit_shape(["230"], "220") == "230"
    assert fit_shape(True, "0") == "1"


def test_set_setting_ignores_keys_studio_did_not_emit():
    settings = {"nozzle_temperature": ["220", "220"]}
    assert set_setting(settings, "nozzle_temperature", 230) is True
    assert settings["nozzle_temperature"] == ["230", "230"]
    assert set_setting(settings, "made_up_key", 1) is False
    assert "made_up_key" not in settings
    assert set_setting(settings, "nozzle_temperature", 230) is False


def test_slot_setting_only_touches_its_own_block_of_the_list():
    # Studio stores 3 nozzle variants per slot, slot after slot.
    settings = {"nozzle_temperature": [str(v) for v in (220, 221, 222, 230, 231, 232)]}
    assert set_slot_setting(settings, "nozzle_temperature", 199, slot=1, slots=2) is True
    assert settings["nozzle_temperature"] == ["220", "221", "222", "199", "199", "199"]


def test_filament_override_changes_only_the_matching_slot():
    settings = {
        "filament_settings_id": ["a", "b"],
        "nozzle_temperature": ["220", "220", "220", "220"],
        "different_settings_to_system": ["", "", "", ""],
    }
    slots = [slot("Bambu PLA Basic"), slot("Bambu PLA Matte")]
    changed = apply_filament_overrides(settings, slots, {"PLA Matte": {"nozzle_temperature": 230}})
    assert changed == {1: ["nozzle_temperature"]}
    assert settings["nozzle_temperature"] == ["220", "220", "230", "230"]
    assert settings["different_settings_to_system"] == ["", "", "nozzle_temperature", ""]


def test_specific_override_beats_broader_one():
    settings = {"filament_settings_id": ["a"], "nozzle_temperature": ["220"],
                "different_settings_to_system": ["", "", ""]}
    overrides = {"PLA Matte": {"nozzle_temperature": 230}, "PLA": {"nozzle_temperature": 210},
                 "*": {"nozzle_temperature": 200}}
    apply_filament_overrides(settings, [slot("Bambu PLA Matte")], overrides)
    assert settings["nozzle_temperature"] == ["230"]


def test_selectors_match_family_material_and_everything():
    settings = {"filament_settings_id": ["a", "b"], "nozzle_temperature": ["1", "1"], "filament_type": ["x", "x"],
                "different_settings_to_system": ["", "", "", ""]}
    slots = [slot("Bambu PETG HF", "PETG"), slot("Bambu PLA Silk+")]
    apply_filament_overrides(settings, slots, {"PETG": {"nozzle_temperature": 250}})
    assert settings["nozzle_temperature"] == ["250", "1"]
    apply_filament_overrides(settings, slots, {"pla silk+": {"nozzle_temperature": 230}})
    assert settings["nozzle_temperature"] == ["250", "230"]
    apply_filament_overrides(settings, slots, {"*": {"nozzle_temperature": 210}})
    assert settings["nozzle_temperature"] == ["210", "210"]


def test_mark_modified_builds_the_process_filament_printer_list_like_studio():
    settings = {"filament_settings_id": ["a", "b"]}
    mark_modified(settings, ["layer_height"])
    mark_modified(settings, ["nozzle_temperature", "layer_height"], slot=1)
    mark_modified(settings, ["layer_height"])
    assert settings["different_settings_to_system"] == ["layer_height", "", "nozzle_temperature;layer_height", ""]


def test_process_customs_reads_the_designers_changes_from_the_process_entry():
    source = {"different_settings_to_system": ["sparse_infill_density;enable_support;print_settings_id", "x"],
              "sparse_infill_density": "35%", "enable_support": "1", "print_settings_id": "0.20mm Standard @BBL A1M"}
    assert process_customs(source) == {"sparse_infill_density": "35%", "enable_support": "1"}
    assert process_customs({"different_settings_to_system": ["", ""]}) == {}
    assert process_customs({}) == {}


def test_carry_customs_drops_settings_tied_to_the_old_nozzle_or_printer():
    customs = {"sparse_infill_density": "35%", "line_width": "0.42", "outer_wall_speed": "120",
               "enable_support": "1", "not_in_new_preset": "1"}
    out = {"sparse_infill_density": "15%", "line_width": "0.5", "outer_wall_speed": "200", "enable_support": "0"}

    applied, skipped = carry_customs(customs, dict(out), same_printer=False, same_nozzle=False)
    assert applied == ["sparse_infill_density", "enable_support"]
    assert set(skipped) == {"line_width", "outer_wall_speed", "not_in_new_preset"}

    kept = dict(out)
    applied, skipped = carry_customs(customs, kept, same_printer=True, same_nozzle=True)
    assert kept["outer_wall_speed"] == "120" and kept["line_width"] == "0.42"
    assert skipped == ["not_in_new_preset"]

    nozzle_only = dict(out)
    carry_customs(customs, nozzle_only, same_printer=True, same_nozzle=False)
    assert nozzle_only["line_width"] == "0.5" and nozzle_only["sparse_infill_density"] == "35%"


def test_process_overrides_and_colours():
    settings = {"filament_settings_id": ["a"], "outer_wall_speed": "200", "filament_colour": ["#111111", "#222222"]}
    assert apply_process_overrides(settings, {"outer_wall_speed": 120, "unknown": 1}) == ["outer_wall_speed"]
    assert settings["outer_wall_speed"] == "120"
    assert settings["different_settings_to_system"][0] == "outer_wall_speed"
    set_filament_colors(settings, "#FF0000", slots=[1])
    assert settings["filament_colour"] == ["#111111", "#FF0000"]


def test_prime_tower_is_restored_when_studio_turned_it_off_for_a_multicolour_project():
    source = {"enable_prime_tower": "1", "different_settings_to_system": ["", "", "", ""]}
    out = {"enable_prime_tower": "0", "filament_colour": ["#A27428", "#FFFFFF"],
           "different_settings_to_system": ["enable_support;enable_prime_tower", "", "", ""]}
    assert restore_prime_tower(source, out) is True
    assert out["enable_prime_tower"] == "1"
    assert out["different_settings_to_system"][0] == "enable_support"


def test_prime_tower_stays_off_for_one_colour_or_when_the_designer_turned_it_off():
    one_colour = {"enable_prime_tower": "0", "filament_colour": ["#FFFFFF", "#ffffff"]}
    assert restore_prime_tower({"enable_prime_tower": "1"}, one_colour) is False
    designer_off = {"enable_prime_tower": "1", "different_settings_to_system": ["enable_prime_tower", ""]}
    two_colours = {"enable_prime_tower": "0", "filament_colour": ["#000000", "#FFFFFF"]}
    assert restore_prime_tower(designer_off, two_colours) is False
    assert two_colours["enable_prime_tower"] == "0"
