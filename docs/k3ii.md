# PENTAX K-3 II support

This pack covers ten single-curve Custom Images of the PENTAX K-3 II from
firmware `1.12`: **Natural**, **Bright**, **Portrait**, **Landscape**,
**Vibrant**, **Radiant**, **Muted**, **Bleach Bypass**, **Reversal Film**, and
**Monochrome**. Its numerical data (`data/k3ii/k3ii-color-tables.json`) comes
from `pentax-k3ii-firmware-analysis` at revision
`c91ec9803f28055ead3ff7b52c879cfff70ecf81`.

The exported DCP carries `UniqueCameraModel = "PENTAX K-3 II"`, so Adobe
Lightroom shows it only when editing a K-3 II RAW file.

## How K-3 II differs from K-3 Mark III and Q7

- **Colour pipeline (`k3ii_engine.py`)**: K-3 II uses the same integer CC0, YC,
  chroma-suppression, and 256-entry regular / Reversal Film gamma architecture
  as K-3 Mark III rather than Q7's 9 × 9 × 9 LUT, with four differences verified
  against firmware `1.12` in Unicorn:
  1. Regular gamma stores 5-column families (`v` thresholds 256, 512, 1024, 2048;
     highlight-correction factor 512 / 256; floor `v >= 128`).
  2. `YC` registers use **Q12** (`1.0 = 4096`), so `K3IIEngine.camera()` divides
     them by `16.0` for `CameraColour`'s `yc_unit = 256.0` interface.
  3. **Adobe RGB** multiplies `color_space_matrix` into `CC0` and uses rotated
     `YCOF` toning offsets, without re-encoding the 256-point gamma curve.
  4. `DNG ColorMatrix1/2` use firmware `1.12` rational tables scaled to match
     public native K-3 II DNG sample `#1376`.
- **Native DNG previews (`raw.py`)**: Reads native K-3 II 14-bit Bayer DNG
  captures (`6080 × 4032`, `PentaxModelID = 0x1309C`) and MakerNote tags
  `0x001F` (Saturation), `0x0020` (Contrast), `0x0067` (Hue), `0x006C` (Key),
  `0x006D` (Highlight Contrast), `0x006E` (Shadow Contrast), `0x006F`
  (Highlight/Shadow Adjustment enable), and `0x007F` (Toning on Muted / Bleach
  Bypass). Missing optional tags emitted in `Auto` picture mode default to `0`.

## Current limits

- **Excluded Custom Image**: `Cross Processing` (mode 9) applies separate per-channel
  RGB gamma curves in firmware and is not included in the single-curve pack.
- **Monochrome filter effects and sharpness**: Only standard Monochrome (no
  filter) is modelled; sharpness, noise reduction, and lens corrections remain
  outside color profiles.
- **RAW formats**: Preview and calibration import accept camera-native K-3 II
  DNG files; PEF preview and in-camera K-3 II 1.12 RAW/JPEG ΔE measurements are
  not included yet.
