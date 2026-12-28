import re
import zipfile

import pytest

from bambu_easy.plate import bed_size_from_settings, ensure_on_plate, fit_plates_to_bed, plate_columns
from bambu_easy.threemf import ThreeMFError, plate_count, read_project_settings

BED = {"printable_area": ["0x0", "256x0", "256x256", "0x256"]}


def _item_translation(path):
    import re
    with zipfile.ZipFile(path) as zf:
        model = zf.read("3D/3dmodel.model").decode()
    nums = [float(n) for n in re.search(r'<item[^>]*transform="([^"]+)"', model).group(1).split()]
    return nums[9], nums[10]


def test_bed_size_comes_from_printable_area():
    assert bed_size_from_settings({"printable_area": ["0x0", "180x0", "180x180", "0x180"]}) == (180, 180)
    assert bed_size_from_settings({}) == (256.0, 256.0)


def test_single_plate_object_off_the_bed_is_centred(make_3mf):
    path = make_3mf(settings=BED, offset=(-153.6, 300.0), size=20)
    moved, message = ensure_on_plate(str(path), BED)
    assert moved == 1 and message.startswith("centred")
    x, y = _item_translation(path)
    assert (x + 10, y + 10) == pytest.approx((128, 128))


def test_object_already_on_the_bed_is_left_alone(make_3mf):
    path = make_3mf(settings=BED, offset=(100.0, 100.0))
    before = path.read_bytes()
    assert ensure_on_plate(str(path), BED) == (0, "already on plate")
    assert path.read_bytes() == before


def test_multi_plate_projects_are_never_rearranged(make_3mf):
    # Plates after the first sit outside plate 1's bounds on purpose.
    path = make_3mf(plates=3, settings=BED, offset=(-153.6, 300.0))
    before = path.read_bytes()
    assert plate_count(path) == 3
    assert ensure_on_plate(str(path), BED) == (0, "multi-plate project left as-is")
    assert path.read_bytes() == before


def test_unreadable_projects_raise_a_clear_error(tmp_path):
    bad = tmp_path / "bad.3mf"
    bad.write_text("not a zip")
    with pytest.raises(ThreeMFError, match="not a readable 3MF"):
        read_project_settings(bad)
    no_settings = tmp_path / "plain.3mf"
    with zipfile.ZipFile(no_settings, "w") as zf:
        zf.writestr("3D/3dmodel.model", "<model/>")
    with pytest.raises(ThreeMFError, match="Open it in Bambu Studio"):
        read_project_settings(no_settings)


def _bed(width, depth, height, exclude=()):
    return {"printable_area": ["0x0", f"{width}x0", f"{width}x{depth}", f"0x{depth}"],
            "printable_height": str(height), "bed_exclude_area": list(exclude)}


A1_MINI, P2S = _bed(180, 180, 180), _bed(256, 256, 256)
X1C = _bed(256, 256, 250, ["0x0", "18x0", "18x28", "0x28"])


def _plated_3mf(path, placements, size=20.0):
    """A project with one 20 mm cube per placement, each (plate_index, x, y) at its lower-left corner."""
    mesh = ("<mesh><vertices>"
            + "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x in (0, size) for y in (0, size) for z in (0, size))
            + "</vertices><triangles/></mesh>")
    objects = "".join(f'<object id="{i + 1}" type="model">{mesh}</object>' for i in range(len(placements)))
    items = "".join(f'<item objectid="{i + 1}" transform="1 0 0 0 1 0 0 0 1 {x} {y} 0"/>'
                    for i, (_, x, y) in enumerate(placements))
    plates = ""
    for plate in range(max(p for p, _, _ in placements) + 1):
        instances = "".join(
            f'<model_instance><metadata key="object_id" value="{i + 1}"/>'
            f'<metadata key="instance_id" value="0"/></model_instance>'
            for i, (p, _, _) in enumerate(placements) if p == plate)
        plates += f'<plate><metadata key="plater_id" value="{plate + 1}"/>{instances}</plate>'
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("3D/3dmodel.model", f"<model><resources>{objects}</resources><build>{items}</build></model>")
        zf.writestr("Metadata/model_settings.config", f"<config>{plates}</config>")
    return str(path)


def _corners(path):
    with zipfile.ZipFile(path) as zf:
        model = zf.read("3D/3dmodel.model").decode()
    return [tuple(float(n) for n in t.split()[9:11]) for t in re.findall(r'transform="([^"]+)"', model)]


@pytest.mark.parametrize("count, cols", [(1, 1), (2, 2), (4, 2), (5, 3), (9, 3), (10, 4)])
def test_plate_grid_columns_match_studio(count, cols):
    assert plate_columns(count) == cols


def test_bigger_bed_centres_every_plate_like_studio(tmp_path):
    # A1 mini plates sit 1.2 x 180 = 216 mm apart; on a P2S they are 1.2 x 256 = 307.2 mm apart.
    path = _plated_3mf(tmp_path / "p.3mf", [(0, 80, 80), (1, 216 + 80, 80)])
    settings = dict(P2S, wipe_tower_x=["15", "15"], wipe_tower_y=["140", "140"], prime_tower_width="35")

    notes = fit_plates_to_bed(path, A1_MINI, settings)

    assert _corners(path) == [pytest.approx((118, 118)), pytest.approx((307.2 + 118, 118))]
    assert settings["wipe_tower_x"] == ["53", "53"] and settings["wipe_tower_y"] == ["178", "178"]
    assert notes == ["Centred the objects on the larger 256 x 256 mm bed"]


def test_smaller_bed_keeps_plates_that_fit_and_centres_the_rest(tmp_path):
    path = _plated_3mf(tmp_path / "p.3mf", [(0, 10, 10), (1, 307.2 + 200, 10)])

    notes = fit_plates_to_bed(path, P2S, dict(A1_MINI))

    assert _corners(path) == [pytest.approx((10, 10)), pytest.approx((216 + 80, 80))]
    assert notes == ["Re-centred plate 2 to fit the smaller bed"]


def test_no_print_corner_moves_objects_that_overlap_it(tmp_path):
    path = _plated_3mf(tmp_path / "p.3mf", [(0, 0, 0)])

    fit_plates_to_bed(path, P2S, dict(X1C))

    # Studio aims for the middle of the area beside the corner, less half its 10 mm margin.
    assert _corners(path) == [pytest.approx(((256 + 18) / 2 - 5 - 10, (256 + 28) / 2 - 5 - 10))]


def test_same_bed_leaves_the_project_untouched(tmp_path):
    path = _plated_3mf(tmp_path / "p.3mf", [(0, 10, 10), (1, 307.2 + 10, 10)])
    before = open(path, "rb").read()
    assert fit_plates_to_bed(path, X1C, dict(P2S)) == []
    assert open(path, "rb").read() == before


def test_prime_tower_counts_as_part_of_the_plate_on_a_smaller_bed(tmp_path):
    # The objects alone would fit an A1 mini, but the tower in the P2S corner would not. Leaving the
    # objects and clamping the tower onto them is what made Studio report G-code conflicts.
    path = _plated_3mf(tmp_path / "p.3mf", [(0, 60, 60)])
    settings = dict(A1_MINI, enable_prime_tower="1", filament_colour=["#000000", "#FFFFFF"],
                    wipe_tower_x=["165"], wipe_tower_y=["200"], prime_tower_width="35", prime_tower_brim_width="3")

    assert fit_plates_to_bed(path, P2S, settings) == ["Re-centred plate 1 to fit the smaller bed"]

    (x, y), = _corners(path)
    tower_x, tower_y = float(settings["wipe_tower_x"][0]), float(settings["wipe_tower_y"][0])
    assert (tower_x - x, tower_y - y) == pytest.approx((105, 140))
    assert 0 <= tower_x - 3 and tower_x + 35 + 3 <= 180 and 0 <= tower_y - 3 and tower_y + 35 + 3 <= 180
