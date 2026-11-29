"""Verify the machine-readable three-camera Lightroom Classic 16.0.1 chart validation data."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs" / "lightroom-chart-validation.json"
FORBIDDEN_FRAGMENTS = ("C:\\", "C:/", "v:\\", "v:/", "yunhy", "OneDrive", ".gemini")


def test_lightroom_chart_validation_structure_and_hygiene():
    raw_text = EVIDENCE.read_text(encoding="utf-8")
    for fragment in FORBIDDEN_FRAGMENTS:
        assert fragment not in raw_text

    data = json.loads(raw_text)
    assert data["lightroom_version"] == "16.0.1"
    assert set(data["cameras"]) == {"k3iii", "k3ii", "q7"}
    assert len(data["cases"]) == 14


def test_lightroom_chart_validation_metrics():
    data = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    cams = data["cameras"]
    cases = data["cases"]

    k3iii_dcp = cams["k3iii"]["offline_dcp"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"]
    assert abs(k3iii_dcp - 1.236) < 0.01
    assert cases["k3iii-fw-shot"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"] < cases["k3iii-camera-landscape"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"]
    assert cases["k3iii-camera-landscape"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"] < cases["k3iii-adobe-standard"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"]

    k3ii_model = cams["k3ii"]["offline_model"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"]
    k3ii_dcp = cams["k3ii"]["offline_dcp"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"]
    assert abs(k3ii_model - 0.433) < 0.01
    assert abs(k3ii_dcp - 0.440) < 0.01
    assert cases["k3ii-fw-natural"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"] < cases["k3ii-old-composed-tone"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"]
    assert cases["k3ii-old-composed-tone"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"] < cases["k3ii-adobe-standard"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"]

    q7_dcp = cams["q7"]["offline_dcp"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"]
    assert abs(q7_dcp - 0.866) < 0.01
    assert cases["q7-fw-landscape"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"] < cases["q7-adobe-standard"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"]
    assert cases["q7-fw-landscape-lens"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"] < cases["q7-fw-landscape"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"]


def test_lightroom_in_camera_developments_all_23_modes():
    data = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    incam = data["in_camera_developments"]
    assert len(incam["developments"]) == 25
    mm = incam["lightroom_cases"]
    assert len(mm) == 31

    for cid, case in mm.items():
        if cid.startswith(("k3iii-dev-", "q7-dev-")):
            assert case["enable_lens_corrections"] is False
            lr00 = case["patches_vs_camera_jpeg"]["d65"]["de00_mean"]
            assert lr00 < case["adobe_standard_vs_camera_jpeg_d65_de00"]

    assert abs(mm["k3iii-dev-gold"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"] - 1.76) < 0.05
    assert abs(mm["k3iii-dev-bleach-bypass"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"] - 1.71) < 0.05
    assert abs(mm["q7-dev-bleach-bypass"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"] - 1.96) < 0.05
    assert abs(mm["q7-dev-reversal-daylight"]["patches_vs_camera_jpeg"]["d65"]["de00_mean"] - 3.77) < 0.05
