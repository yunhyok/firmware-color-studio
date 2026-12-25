"""Firmware-free tests of the Cross Processing presets; the expected values come from the original code."""
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pytest

from firmware_color_studio import cross, enhanced, profiles

K3III, K3II, Q7 = "pentax-k3iii", "pentax-k3ii", "pentax-q7"
# tools/check_cross.py wrote this from the cameras' own code running in an emulator.
RECORD = json.loads((Path(__file__).resolve().parents[1] / "docs/cross-processing-verification.json").read_text(encoding="utf-8"))
CASES = [(camera_id, case) for camera_id, record in RECORD.items() for case in record["cases"]]
# Published by the analysis repositories: the tone tables (pentax-k3ii-firmware-analysis, analysis/cross-processing.json)
# and each preset's R, G, B and Y curves (pentax-k3iii-firmware-analysis, analysis/cross-presets.json).
TABLE_SHA256 = ("4cc41da3acb5828e88035da5ffd74791348aaa62ee5c73db18abc2693eeab43e",
                "e53c78bb2af8d420fb74abede6855b2eb8b5b3843ccfacb4483c61ebdd44c5c5",
                "1f932e8498b124be347150e567d31dd9e53dc25e578ccc683eef5a8bee68177d")
RGBY_AT_32 = ([9363, 11575, 10727, 10813], [11991, 12488, 11561, 12233], [10260, 8557, 11217, 9370])
RGBY_SHA256 = ("e3b1e6ea944417cfc4ec0b27b083f59114eb288b9ba816435ffb454f8808d985",
               "a22eb159994f73e90c43447516805debe4a59ef7242cbbf431e2e12b90ae19d2",
               "cfc8bb68e19af6cc30ac6ea72416283eeb106517de01cd1d64fd282739900f8b")


def digest(values):
    return sha256(np.asarray(values, dtype="<u2").tobytes()).hexdigest()


def camera(camera_id, index, space="srgb"):
    recipe = profiles.default_recipe(cross.MODES[index], camera_id)
    recipe["color_space"] = space
    return profiles.camera_for_recipe(recipe)


def test_the_record_covers_every_preset_of_every_camera():
    assert sorted((camera_id, case["preset"], case["space"]) for camera_id, case in CASES) == sorted(
        (camera_id, preset, space) for camera_id in profiles.list_cameras() for preset in (1, 2, 3) for space in ("srgb", "adobergb"))


@pytest.mark.parametrize(("camera_id", "case"), CASES, ids=[f'{c}-{case["preset"]}-{case["space"]}' for c, case in CASES])
def test_presets_equal_the_original_code(camera_id, case):
    model = camera(camera_id, case["preset"] - 1, case["space"])
    assert model.cc0.ravel().tolist() == case["cc0"]
    assert model.yc.ravel().tolist() == case["yc"]
    assert list(model.chroma_offset) == case["chroma_offset"]
    assert digest(model.curves) == case["curves_u16_sha256"]
    if camera_id == Q7:
        assert digest(model.table[1]) == case["table_u16_sha256"]


def test_tables_and_curves_match_what_the_analysis_repositories_publish():
    k3ii, k3iii, q7 = (cross._data(profiles._pack(camera_id).directory)[2] for camera_id in (K3II, K3III, Q7))
    assert np.array_equal(k3ii, k3iii)                      # both firmwares hold the same three tables
    assert tuple(digest(table) for table in k3ii) == TABLE_SHA256
    for index in range(3):
        rgb = camera(K3II, index).curves.astype(np.int64)
        rgby = np.vstack((rgb, (77 * rgb[0] + 150 * rgb[1] + 29 * rgb[2]) >> 8))
        assert rgby[:, 32].tolist() == RGBY_AT_32[index] and digest(rgby) == RGBY_SHA256[index]
        # The K-3 Mark III writes the upper ten bits of the same curves to its gamma tables.
        assert camera(K3III, index).curves[:, 512].tolist() == [value >> 4 for value in RGBY_AT_32[index][:3]]
    # pentax-q7-firmware-analysis, analysis/cross-processing.json: the second table falls after its peak.
    assert (q7.max(axis=1).tolist(), q7[:, -1].tolist()) == ([4095, 3372, 4095], [4095, 3340, 4095])
    assert [int((np.diff(table) < 0).sum()) for table in q7] == [0, 20, 0]


@pytest.mark.parametrize("camera_id", [K3III, K3II, Q7])
def test_presets_are_fixed_and_need_the_enhanced_format(camera_id):
    modes = profiles.list_modes(camera_id)
    assert list(modes)[-3:] == list(cross.MODES)
    for mode in cross.MODES:
        info = modes[mode]
        assert not info["plain_dcp"] and not info["toning"] and not any(info["controls"].values())
        assert info["label"] == f"Cross Processing Preset {mode[-1]} (크로스 프로세스 프리셋 {mode[-1]})"
        recipe = profiles.default_recipe(mode, camera_id)
        assert profiles.needs_enhanced(recipe)
        with pytest.raises(ValueError, match="enhanced profile"):
            profiles.build_profile(recipe)
        with pytest.raises(ValueError, match="toning"):
            profiles.validate_recipe({**recipe, "toning": 1})
        moved = {**recipe, "settings": dict.fromkeys(recipe["settings"], -3)}       # the settings are the preset's own
        assert np.array_equal(profiles.camera_for_recipe(moved).curves, profiles.camera_for_recipe(recipe).curves)
        assert profiles.profile_name(moved) == profiles.profile_name(recipe)
    assert not profiles.needs_enhanced(profiles.default_recipe("natural", camera_id))
    # Only the K-3 II presets carry a toning colour: cyan, red and yellow.
    tinted = [any(camera(camera_id, index).chroma_offset) for index in range(3)]
    assert tinted == [camera_id == K3II] * 3


@pytest.mark.parametrize("camera_id", [K3III, K3II, Q7])
def test_bundle_renders_the_preset(camera_id):
    recipe = profiles.default_recipe(cross.MODES[2], camera_id)
    bundle = enhanced.build_enhanced(recipe)
    assert bundle.report["xmp_filename"].startswith(f"{camera_id}-cross-processing-3-")
    patches = np.array([[0.18, 0.18, 0.18], [0.6, 0.6, 0.6], [0.3, 0.1, 0.05], [0.05, 0.2, 0.4]])
    rendered = enhanced.render_enhanced(patches, bundle, -0.5)
    assert np.abs(rendered - profiles.camera_for_recipe(recipe).render(patches)).max() < 0.02
    assert np.ptp(rendered[0]) > 0.02                       # grey takes a colour
