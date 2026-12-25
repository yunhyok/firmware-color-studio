# PENTAX K-3 II support

This pack covers ten single-curve Custom Images of the PENTAX K-3 II from
firmware `1.12`: **Natural**, **Bright**, **Portrait**, **Landscape**,
**Vibrant**, **Radiant**, **Muted**, **Bleach Bypass**, **Reversal Film**, and
**Monochrome**. Its numerical data (`data/k3ii/k3ii-color-tables.json`) comes
from `pentax-k3ii-firmware-analysis` at revision
`6af10349183e7639c7ea909afd574a2388aca3d3`.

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

## Real ColorChecker verification (firmware 1.12)

A native K-3 II ColorChecker Classic DNG shot on firmware `1.12` (`20240524-IMGP5342.DNG`, **Natural** factory settings, sRGB, ISO 100) was compared against its camera-rendered JPEG (`SubIFD1:PreviewImage`) both offline and in **Adobe Lightroom Classic 16.0.1** (`ProcessVersion = "15.4"`). [Machine-readable evidence](lightroom-chart-validation.json)

- **Offline firmware model**: 24-patch mean **ΔE00 0.43** (**ΔE76 0.61**, max `1.10`), 16×16 flat-block mean ΔE00 `0.44`.
- **Offline Studio DCP renderer**: 24-patch mean **ΔE00 0.44** (**ΔE76 0.61**, max `1.23`), 16×16 flat-block mean ΔE00 `0.44`.
- **Lightroom Classic 16.0.1 (`K-3 II Firmware Natural`)**: 24-patch mean **ΔE00 1.99** (**ΔE76 3.51**, flat-block `2.01`), compared with Adobe `Camera Natural` (`1.79` / `3.19`, flat-block `1.25`), the earlier `#1376` Composed Tone test profile (`2.59` / `3.86`), and `Adobe Standard` (`3.12` / `6.55`). Most of the difference relative to the offline DCP comes from Lightroom PV 15.4's highlight roll-off (`white` −4.8 L*, `neutral 8` −5.6 L*).

## Current limits

- **Cross Processing**: the three presets are offered as DCP + XMP with their per-channel
  tone tables and toning colours ([cross-processing.md](cross-processing.md)). Random and the
  favourites are not offered, and no K-3 II Cross Processing photograph was compared.
- **Monochrome filter effects and sharpness**: Only standard Monochrome (no
  filter) is modelled; sharpness, noise reduction, and lens corrections remain
  outside color profiles.
- **RAW formats & untested modes**: Preview and calibration import accept camera-native
  K-3 II DNG files (PEF preview is not included). Only **Natural** at factory settings
  has been measured against an in-camera firmware `1.12` ColorChecker JPEG and
  Lightroom export; the other nine Custom Images, non-zero sliders, and high ISOs rest
  on Unicorn emulator verification against `fwdc230b.bin`.
