"""Firmware-free tests for the PENTAX K-3 II pack, engine, DNG tags, CLI, and GUI."""

from contextlib import nullcontext
from hashlib import sha256
import json
import struct
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from firmware_color_studio import app, cli, cross, dcp, enhanced, k3ii_engine, profiles, raw
import test_raw

K3II = "pentax-k3ii"
MODES = k3ii_engine.MODES


def test_k3ii_manifest_and_source_hashes():
    manifest = json.loads((k3ii_engine.PACK_DIRECTORY / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["camera_id"] == K3II
    assert manifest["camera_model"] == "PENTAX K-3 II"
    assert manifest["firmware_version"] == "1.12"
    assert manifest["pack_version"] == "1.12-1"
    assert manifest["source_revision"] == "6af10349183e7639c7ea909afd574a2388aca3d3"
    record = manifest["files"]["k3ii-color-tables.json"]
    raw_bytes = k3ii_engine.TABLES.read_bytes()
    assert record["bytes"] == len(raw_bytes)
    assert record["sha256"] == sha256(raw_bytes).hexdigest()


def test_k3ii_engine_register_model_and_adobe_curve_behavior():
    engine = k3ii_engine.K3IIEngine.load()
    assert tuple(engine.modes) == MODES

    for mode, entry in engine.modes.items():
        regs = entry["default_registers"]
        fac = engine.factory_settings(mode)
        assert engine.cc0(mode, fac["saturation"]) == regs["cc0"]
        assert engine.yc(mode, fac["hue"]) == regs["yc"]

    # K-3 II CameraColour receives yc / 16.0 (Q12 -> yc_unit=256) and keeps gamma linear/non-reencoded for AdobeRGB.
    cam_srgb = engine.camera("natural", "srgb", saturation=2, hue=1, contrast=-1)
    cam_adobe = engine.camera("natural", "adobergb", saturation=2, hue=1, contrast=-1)
    np.testing.assert_allclose(cam_srgb.yc * 16.0, np.array(engine.yc("natural", 1)).reshape(3, 3))
    np.testing.assert_array_equal(cam_srgb.curves, cam_adobe.curves)
    assert not np.array_equal(cam_srgb.cc0, cam_adobe.cc0)

    # DNG ColorMatrix1/2 match published reference DNG #1376 within rational rounding.
    cm1, cm2 = engine.dng_color_matrices()
    assert cm1[0, 0] == pytest.approx(63999 / 65536, abs=1e-4)
    assert cm2[0, 0] == pytest.approx(56474 / 65536, abs=1e-4)

    # Expanded NEON curve has 1280 points with constant 256-entry tail.
    g = engine.gamma("bright", contrast=1)
    exp = engine.expand_gamma(g)
    assert len(exp) == 1280
    assert exp[-256:] == [g[-1]] * 256


def test_k3ii_profiles_dcp_enhanced_and_verify():
    assert set(profiles.list_modes(K3II)) == {*MODES, *cross.MODES}
    with pytest.raises(ValueError, match="unsupported Custom Image"):
        profiles.default_recipe("satobi", K3II)
    with pytest.raises(ValueError, match="unsupported Custom Image"):
        profiles.default_recipe("cross-processing", K3II)

    for mode in MODES:
        recipe = profiles.default_recipe(mode, K3II)
        data, report = profiles.build_profile(recipe)
        parsed = dcp.read_dcp(data)
        assert b"PENTAX K-3 II\x00" in data
        assert report["camera_id"] == K3II
        assert "K-3 II Firmware" in parsed["ProfileName"]

    toned = profiles.validate_recipe({**profiles.default_recipe("bleach-bypass", K3II), "toning": 1})
    bundle = enhanced.build_enhanced(toned)
    assert bundle.report["camera_id"] == K3II
    assert bundle.xmp and bundle.dcp

    rgb = np.array([[[0.2, 0.3, 0.1]]], dtype=np.float32)
    converted, baseline = profiles.preview_inputs(rgb, -0.3, K3II)
    k3, k3ii = (profiles._pack(cam).engine.common_matrix() for cam in (profiles.CAMERA_ID, K3II))
    assert np.allclose(converted @ k3ii.T, rgb @ k3.T)
    assert baseline == pytest.approx(-0.3)

    report = cli.verify()
    assert set(report["cameras"][K3II]) == {*MODES, *cross.MODES}
    assert all(record["render_ok"] for record in report["cameras"][K3II].values())
    assert len({record["sha256"] for record in report["cameras"][K3II].values()}) == len(MODES) + len(cross.MODES)


def _k3ii_note(override=None):
    tags = {
        0x0005: test_raw._long(0x1309C),
        0x0008: test_raw._short(4),
        0x0037: test_raw._short(0),
        0x004F: test_raw._short(8),
        0x001F: test_raw._short(5, 5),
        0x0020: test_raw._short(2, 2),
        0x0067: test_raw._short(4, 4),
        0x006C: (8, 2, struct.pack("<2h", -2, 0)),
        0x006D: (8, 2, struct.pack("<2h", 3, 0)),
        0x006E: (8, 2, struct.pack("<2h", -1, 0)),
        0x006F: (1, 1, b"\x01"),
        0x007F: test_raw._short(3),
        0x0085: test_raw._bytes(bytes(4)),
    }
    tags.update(override or {})
    return b"PENTAX \0II" + test_raw._ifd(tags, "<", offset=10)


_K3II = {
    256: test_raw._long(6080),
    257: test_raw._long(4032),
    258: test_raw._short(14),
    272: test_raw._bytes(b"PENTAX K-3 II\0", 2),
    305: test_raw._bytes(b"PENTAX K-3 II Ver. 1.12\0", 2),
    50708: test_raw._bytes(b"PENTAX K-3 II\0", 2),
}


def test_k3ii_dng_tags_auto_mode_and_pef_rejection(tmp_path, monkeypatch):
    path = test_raw._dng(tmp_path / "k3ii.dng", {**_K3II, 50740: test_raw._bytes(_k3ii_note())})
    mosaic = test_raw._Mosaic()
    mosaic.sizes = SimpleNamespace(top_margin=3, left_margin=2, raw_width=6080, raw_height=4032)
    monkeypatch.setattr(raw.rawpy, "imread", lambda _: nullcontext(mosaic))

    image = raw.load_raw(path)
    assert (image.metadata["camera_id"], image.metadata["model"]) == (K3II, "PENTAX K-3 II")
    assert (image.metadata["mode"], image.metadata["toning"]) == ("bleach-bypass", 3)
    assert image.metadata["settings"] == {
        "saturation": -3, "hue": 1, "key": -2, "contrast": 2, "highlight": 3, "shadow": -1,
    }
    assert image.warnings == []

    # When 0x006F (Highlight/Shadow Adj) is 0, 0x006D/0x006E are gated to 0.
    hs_off = raw.load_raw(test_raw._dng(path, {**_K3II, 50740: test_raw._bytes(_k3ii_note({0x006F: (1, 1, b"\x00")}))}))
    assert hs_off.metadata["settings"]["highlight"] == 0 and hs_off.metadata["settings"]["shadow"] == 0

    # Auto picture mode (public sample #1376): only 0x001F & 0x0020 present; optional tags default to 0.
    auto_raw = b"PENTAX \0II" + test_raw._ifd({
        0x0005: test_raw._long(0x1309C), 0x0008: test_raw._short(4), 0x0037: test_raw._short(0),
        0x004F: test_raw._short(0), 0x001F: test_raw._short(1, 1), 0x0020: test_raw._short(1, 1),
        0x0085: test_raw._bytes(bytes(4)),
    }, "<", offset=10)
    auto_img = raw.load_raw(test_raw._dng(path, {**_K3II, 50740: test_raw._bytes(auto_raw)}))
    assert auto_img.metadata["mode"] == "natural"
    assert auto_img.metadata["settings"] == {k: 0 for k in k3ii_engine.SLIDERS}
    assert auto_img.warnings == []

    np.testing.assert_array_equal(raw.read_calibration(path, K3II), [np.eye(3), np.eye(3) * 2])

    # Native K-3 II PEF is explicitly rejected until PEF unpacking is supported.
    with pytest.raises(ValueError, match="requires a DNG"):
        raw.load_raw(test_raw._dng(tmp_path / "k3ii.pef", {**_K3II, 50706: None, 50708: None, 37500: test_raw._bytes(_k3ii_note()), 50740: None}))


def test_k3ii_cli_and_gui_camera_switch(tmp_path, monkeypatch):
    recipe = tmp_path / "k3ii.json"
    out = tmp_path / "k3ii.dcp"
    monkeypatch.setattr(sys, "argv", ["fcs", "recipe", str(recipe), "--camera", K3II, "--mode", "radiant"])
    cli.main()
    monkeypatch.setattr(sys, "argv", ["fcs", "export", str(recipe), str(out)])
    cli.main()
    assert b"PENTAX K-3 II\x00" in out.read_bytes()

    if app.QApplication.instance() is None:
        monkeypatch.setattr(app, "QSettings", lambda *args: SimpleNamespace(value=lambda key, default=None: default, setValue=lambda *a: None))
        _qt = app.QApplication([])
    window = app.MainWindow()
    window.camera.setCurrentIndex(window.camera.findData(K3II))
    assert window.recipe["camera_id"] == K3II
    assert [window.mode_list.item(i).data(0x0100) for i in range(window.mode_list.count())] == [*MODES, *cross.MODES]
    assert not window.controls["highlight"][0].isHidden()
    assert not window.controls["shadow"][0].isHidden()
    window.close()
