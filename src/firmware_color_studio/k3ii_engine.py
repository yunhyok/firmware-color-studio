"""PENTAX K-3 II colour parameter calculations without the firmware binary.

Reproduces the integer calculations verified against K-3 II firmware 1.12
(``fwdc230b.bin``) from the published tables in
``data/k3ii/k3ii-color-tables.json`` for the ten single-curve Custom Images.
``tools/k3ii/check_port.py`` compares every output of this module with the
original ARM routines running in Unicorn.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

PACK_DIRECTORY = Path(__file__).resolve().parent / "data" / "k3ii"
TABLES = PACK_DIRECTORY / "k3ii-color-tables.json"
MODES = (
    "natural", "bright", "portrait", "landscape", "vibrant",
    "radiant", "muted", "bleach-bypass", "reversal-film", "monochrome",
)
SLIDERS = ("saturation", "hue", "key", "contrast", "highlight", "shadow")
U32 = 0xFFFFFFFF


def _u32(x: int) -> int:
    return x & U32


def _s16(x: int) -> int:
    return ((x & 0xFFFF) ^ 0x8000) - 0x8000


def _trunc(x: int, d: int) -> int:
    return x // d if x >= 0 else -((-x) // d)


def _q13_mul(left: list[int], right: list[int]) -> list[int]:
    """3x3 matrix product in Q13 (1.0 = 8192)."""
    return [
        _s16(((sum(left[3 * row + k] * right[3 * k + col] for k in range(3)) + 4096) & U32) >> 13)
        for row in range(3)
        for col in range(3)
    ]


class K3IIEngine:
    """Firmware-free PENTAX K-3 II Custom Image colour engine."""

    def __init__(self, tables: dict):
        self.tables = tables
        self.modes = {mode: tables["modes"][mode] for mode in MODES}
        self.gamma_tables = tables["gamma"]

    @classmethod
    def load(cls, path: Path = TABLES) -> "K3IIEngine":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    def settings(self, mode: str, **sliders: int) -> dict[str, int]:
        """Clamp/resolve menu settings (-4..+4) according to the mode's active controls."""
        unknown = set(sliders) - set(SLIDERS)
        if unknown:
            raise ValueError(f"unknown settings: {sorted(unknown)}")
        effective = {}
        for name in SLIDERS:
            value = sliders.get(name, 0)
            if type(value) is not int or not -4 <= value <= 4:
                raise ValueError("settings must be integers within -4..+4")
            rule = self.modes[mode]["sliders"][name]
            effective[name] = value if rule == "slider" else rule
        return effective

    def factory_settings(self, mode: str) -> dict[str, int]:
        record = self.modes[mode]["factory_settings"]
        return {name: record[name] or 0 for name in SLIDERS}

    def factory_toning(self, mode: str) -> int:
        return self.modes[mode]["factory_settings"].get("toning") or 0

    def chroma_offset(self, mode: str, toning: int = 0, color_space: str = "srgb") -> tuple[float, float]:
        """Toning offset added to (Cb, Cr) on the 10-bit (1024 = full range) scale."""
        if type(toning) is not int or not 0 <= toning <= 8:
            raise ValueError("toning must be an integer within 0..8")
        if not self.modes[mode].get("toning"):
            return (0, 0)
        return tuple(self.tables["toning"]["chroma_offsets"][color_space][toning])

    def cc0(self, mode: str, saturation: int = 0, adobe_rgb: bool = False, mode_matrix=None) -> list[int]:
        """CC0 register values (signed 12-bit, 1.0 = 256)."""
        entry = self.modes[mode]
        matrices = self.tables["matrices"]
        common = matrices[entry["common_matrix"]]
        look = list(mode_matrix) if mode_matrix is not None else matrices[entry["mode_matrix"]]
        index = 0 if mode == "monochrome" else self.settings(mode, saturation=saturation)["saturation"] + 4
        selected = matrices[self.tables["saturation_matrix_sets"][entry["saturation_matrices"]][index]]
        stage = _q13_mul(selected, look)
        if adobe_rgb:
            stage = _q13_mul(self.tables["color_space_matrix"], stage)
        combined = _q13_mul(stage, common)
        scaled = [_trunc(v * 256, 8192) for v in combined]
        for row in range(3):
            scaled[3 * row + row] = 256 - sum(scaled[3 * row + col] for col in range(3) if col != row)
        return [max(-2048, min(2047, v)) for v in scaled]

    def yc(self, mode: str, hue: int = 0) -> list[int]:
        """YC conversion matrix (signed 13-bit Q12, 1.0 = 4096)."""
        index = self.settings(mode, hue=hue)["hue"] + 4
        hue_matrix = self.tables["hue_matrix_sets"][self.modes[mode]["hue_matrices"]][index]
        right = self.tables["hue_right_matrix"]
        return [
            max(-4096, min(4095, _s16(((sum(hue_matrix[3 * row + k] * right[3 * k + col] for k in range(3)) + 4096) & U32) >> 13)))
            for row in range(3)
            for col in range(3)
        ]

    def gamma(
        self,
        mode: str,
        key: int = 0,
        contrast: int = 0,
        highlight: int = 0,
        shadow: int = 0,
        highlight_correction: bool = False,
        exposure_gain: int = 0x2000,
    ) -> list[int]:
        """Compute the 256-entry 14-bit gamma curve (max 16384)."""
        kind = self.modes[mode]["gamma"]
        if kind not in ("regular", "reversal"):
            raise ValueError(f"{mode}: gamma kind '{kind}' is not modelled")
        s = self.settings(mode, key=key, contrast=contrast, highlight=highlight, shadow=shadow)
        if kind == "reversal":
            return self._reversal_curve(0, highlight_correction, exposure_gain)
        return self._regular_curve(s["key"], s["contrast"], s["highlight"], -s["shadow"], highlight_correction, exposure_gain)

    def _regular_curve(
        self,
        key: int,
        contrast: int,
        high: int,
        low: int,
        highlight_correction: bool,
        exposure_gain: int,
    ) -> list[int]:
        g = self.gamma_tables
        families, transition, normaliser = g["families"], g["transition_weights"], g["normaliser"]

        def blend(a: int, b: int, weight: int) -> int:
            return _u32(weight * a + _u32(512 - weight) * b + 256) >> 9

        factor = 256 if highlight_correction else 512
        scale = _trunc(g["key_table"][4 + key] * factor, 256)
        v = max(128, min(2048, _u32(exposure_gain * scale) >> 13))
        column = 0 if v < 256 else 1 if v < 512 else 2 if v < 1024 else 3
        j = v >> 4
        target = (118 * normaliser) & 0xFFFF
        curves = []
        for offset in (high, 0, low):
            t = 2 * contrast + offset
            if t > 0:
                first, second, weight = 0, 1, min(512, _trunc(t * 512, 12))
            else:
                first, second, weight = 1, 2, max(0, _trunc((t + 12) * 512, 12))
            left = [blend(a, b, weight) for a, b in zip(families[first][column], families[second][column])]
            right = [blend(a, b, weight) for a, b in zip(families[first][column + 1], families[second][column + 1])]
            a, b = left[j], right[j]
            w = 512 if a <= b else 0 if b >= target else ((target - b) << 9) // (a - b)
            curves.append([blend(p, q, w) for p, q in zip(left, right)])
        out = []
        denom = 0x3F02 * (normaliser >> 6)
        for k in range(256):
            x = k * 16
            candidate = curves[2 if x <= v else 0][k]
            y = curves[1][k]
            if x > v and high:
                if x >= 4 * v:
                    y = candidate
                else:
                    w = transition[max(0, min(96, (32 * x) // v - 32))]
                    y = _u32(candidate * w + y * (2048 - w) + 1024) >> 11
            if x < v and low:
                if x <= v // 4:
                    y = candidate
                else:
                    w = transition[max(0, min(96, (32 * v) // x - 32))]
                    y = _u32(candidate * w + y * (2048 - w) + 1024) >> 11
            out.append(min(_u32(y << 14) // denom, 16384))
        return out

    def _reversal_curve(self, key: int, highlight_correction: bool, exposure_gain: int) -> list[int]:
        g = self.gamma_tables
        curves, bounds, normaliser = g["reversal_curves"], g["reversal_bounds"], g["normaliser"]
        factor = 256 if highlight_correction else 512
        scale = _trunc(g["key_table"][4 + key] * factor, 256)
        v = max(128, min(1024, _u32(exposure_gain * scale) >> 13))
        j = v >> 4
        i = max(index for index, bound in enumerate(bounds) if v >= bound)
        nxt = min(i + 1, len(bounds) - 1)
        a, b = curves[i][j], curves[nxt][j]
        target = (118 * normaliser) & 0xFFFF
        if a <= b:
            wa, wb = 512, 0
        elif b >= target:
            wa, wb = 0, 512
        else:
            wa = ((target - b) << 9) // (a - b)
            wb = _u32(512 - wa)
        denom = 0x3F90 * (normaliser >> 6)
        return [
            min(_u32((_u32(wb * cb + wa * ca + 256) >> 9) << 14) // denom, 16384)
            for ca, cb in zip(curves[i], curves[nxt])
        ]

    @staticmethod
    def expand_gamma(curve: list[int]) -> list[int]:
        """Expand 256 gamma entries into 1280 entries (0..1023 NEON linear + 256 tail)."""
        expanded = []
        for idx, first in enumerate(curve):
            second = curve[min(idx + 1, 255)]
            for lane in range(4):
                step = _s16((_s16(second) - _s16(first)) * lane) >> 2
                expanded.append(max(0, min(0x4000, _s16(first + step))))
        return expanded + [curve[255]] * 256

    def camera(self, mode: str, color_space: str = "srgb", mode_matrix=None, curve=None, toning: int = 0, **sliders):
        """Colour parameters as a color_model.CameraColour.

        Note that K-3 II stores YC in Q12 (1.0 = 4096) while CameraColour
        divides ``yc`` by 256.0, and K-3 II does not re-encode its gamma curve
        for Adobe RGB (it rotates CC0 and uses Adobe RGB chroma offsets only).
        """
        from . import color_model as model

        if color_space not in model.RGB_SPACES:
            raise ValueError("color space must be srgb or adobergb")

        s = self.settings(mode, **sliders)
        cc0 = self.cc0(mode, s["saturation"], adobe_rgb=color_space == "adobergb", mode_matrix=mode_matrix)
        gamma = list(curve) if curve is not None else self.gamma(mode, s["key"], s["contrast"], s["highlight"], s["shadow"])
        curve_array = np.array(gamma, dtype=np.float64)
        csp = self.tables["chroma_suppress"]
        return model.CameraColour(
            cc0=np.array(cc0, dtype=np.float64).reshape(3, 3), cc0_unit=256.0,
            curves=np.stack([curve_array] * 3), curve_max=16384.0,
            yc=np.array(self.yc(mode, s["hue"]), dtype=np.float64).reshape(3, 3) / 16.0,
            csp_enable=bool(csp["control"][0] & 1), csp_offset=tuple(csp["offset"]), csp_gain=tuple(csp["gain"]),
            csp_border=tuple(csp["border"]), chroma_fixed=self.modes[mode]["chroma_fixed"],
            chroma_offset=self.chroma_offset(mode, toning, color_space), name=mode, space=color_space,
        )

    def common_matrix(self) -> np.ndarray:
        """Sensor matrix shared by every Custom Image: white-balanced sensor RGB -> linear sRGB."""
        raw = self.tables["matrices"][self.modes["natural"]["common_matrix"]]
        return np.array(raw, dtype=np.float64).reshape(3, 3) / 8192.0

    def dng_color_matrices(self, row_scale=(1.358386, 1.0, 2.725936)) -> list[np.ndarray]:
        """ColorMatrix1 (illuminant A) and ColorMatrix2 (D65) matching reference K-3 II DNG tags."""
        out = []
        for key in ("illuminant_a", "d65"):
            pairs = self.tables["dng_color_matrix_tables"][key]
            table = np.array([pairs[2 * i] / pairs[2 * i + 1] for i in range(9)], dtype=np.float64).reshape(3, 3)
            out.append(table * np.asarray(row_scale, dtype=np.float64)[:, None])
        return out
