import zipfile

import pytest

from bambu_easy.plate import bed_size_from_settings, ensure_on_plate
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
