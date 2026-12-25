# Cross Processing presets

Each camera pack offers the camera's three Cross Processing presets as **Cross Processing Preset 1 to 3
(크로스 프로세스 프리셋 1~3)**. They exist only as DCP + XMP: the look gives grey a colour, which a DCP
alone cannot hold. Random (shuffle) and the favourites are not offered.

## What the cameras do

A Cross Processing picture is another Custom Image with its settings, followed by one more step: the
gamma curve that all three colours normally share goes through a **tone table of its own for each of
R, G and B**. Each firmware holds three such tables, and a recipe says which table each colour takes.
The three presets are fixed records in the firmware. All of them are built on **Muted**.

| Camera | Preset | Saturation | Key | Contrast | Toning | Table of R, G, B |
|---|---:|---:|---:|---:|---|---|
| K-3 Mark III (2.20) | 1 | +4 | +2 | −4 | none | 0, 1, 2 |
| | 2 | 0 | +4 | −3 | none | 2, 1, 0 |
| | 3 | +1 | +1 | −1 | none | 2, 0, 1 |
| K-3 II (1.12) | 1 | +4 | +2 | −4 | cyan (8) | 0, 1, 2 |
| | 2 | 0 | +4 | −3 | red (4) | 2, 1, 0 |
| | 3 | +1 | +1 | −1 | yellow (2) | 2, 0, 1 |
| Q7 (1.01) | 1 | +4 | 0 | −4 | none | 0, 1, 2 |
| | 2 | +4 | +2 | −4 | none | 2, 1, 0 |
| | 3 | +4 | +2 | −4 | none | 2, 0, 1 |

Highlight and shadow contrast are 0 where the camera has them. The K-3 II and the K-3 Mark III records
hold the same numbers, but the K-3 II keeps Muted's toning colour in the place where other Custom
Images keep the hue, so its presets are toned and the K-3 Mark III's are not. The two K-3 firmwares
hold the same three tables, byte for byte.

| | K-3 Mark III 2.20 | K-3 II 1.12 | Q7 1.01 |
|---|---|---|---|
| Preset records | coordinator object + `0x118`, `0x138`, `0x158` (selection codes 2, 3, 4) | coordinator object `0x40481ae0` + `0xec`, `0x10c`, `0x12c` | `m_tImageIds_Preset1`, `2`, `3` (`0x804dbc64`, `0x804dbc48`, `0x804dbc2c`) |
| Selection | dispatch `0x53126d64`, routine `0x5313de2c` | routine `0x024d9184` | `CrossProcessImageCoordinator_CreateImageId` (`0x804219c8`) |
| Tone tables | `0x53c1578c`, `0x53c15b8c`, `0x53c15fa4` (pointers at `0x54561ae0`), 256 values each | `0x2a1d770`, `0x2a1d970`, `0x2a1db70` (pointers at `0x4040ba60`), 256 values each | `0x804d9c2c`, `0x804d7c2c`, `0x804d5c2c` (pointers `arnpcwCrossProcessToneTableIndex`, `0x80445ad0`), 4096 values each |
| Lookup | 64 steps between table points, the difference truncated toward zero | the same | the table value at the curve's output, no interpolation |
| Result | the three hardware gamma tables (10 bit), re-encoded for Adobe RGB like every K-3 Mark III table | three 256-point curves (14 bit) | the three curves and every point of the 9 × 9 × 9 colour table |

For a curve value `x` (0 to 16384) the K-3 cameras calculate `j, t = divmod(x, 64)` and take
`table[255]` when `j` is 255 or more, otherwise `table[j] + trunc((table[j + 1] − table[j]) · t / 64)`.
The Q7's second table peaks at 3372 and ends at 3340 (of 4095), so the colour that takes it never
reaches full scale.

## In Studio

`cross.py` adds the presets to each pack: the Custom Image is Muted with every setting fixed at the
preset's value, and the camera model's curves (on the Q7 also the table points) go through the
firmware's tables. The records and tables are in `data/<camera>/cross-processing.json`, read from the
firmware. All settings are locked in the window, the output format is DCP + XMP, and
the command line refuses a plain DCP for these modes.

A RAW file shot with Cross Processing does not select a preset by itself: **Use recorded settings**
reports the Custom Image as unsupported, and the preset is chosen from the list.

## Verification against the original code

`tools/check_cross.py` runs the cameras' own routines in a CPU emulator and compares them with
`cross.py`: the preset record the selection routine copies, the tone tables, the colour matrix, the YC
conversion with its toning offset, chroma suppression, and the final curves (K-3 Mark III: the three
hardware gamma tables; K-3 II: the three channel curves; Q7: the curves and the 9 × 9 × 9 table). All
18 cases (three cameras, three presets, sRGB and Adobe RGB) are identical.
[Record](cross-processing-verification.json) · [tests](../tests/test_cross.py)

The tables and curves also agree with what the analysis repositories publish: the SHA-256 of the three
K-3 tables, and the R, G, B and Y curves of each preset (`analysis/cross-presets.json` of the K-3 Mark
III analysis, `analysis/cross-processing.json` of the K-3 II analysis).

```text
python tools/check_cross.py k3iii DECODED_RTOS HARNESS_TOOLS [--output JSON]
python tools/check_cross.py k3ii  DECODED_IMAGE HARNESS_TOOLS [--output JSON]
python tools/check_cross.py q7    FIRMWARE MEMORY_IMAGE [--output JSON]
```

`HARNESS_TOOLS` is the `tools` directory of the camera's analysis repository at the revision in the
pack manifest; the Q7 uses Studio's own `tools/q7`. The firmware is needed only for this check.

## Check against camera JPEGs

Two in-camera developments of the ColorChecker DNGs were made with Cross Processing. Their maker note
(tag `0x0235`) records the recipe, and `tools/chart_session.py` reads it.
[Record](chart-session-validation.json)

| JPEG | Recorded recipe | Compared | Mean ΔE76 | Colours | Greys | Largest |
|---|---|---|---:|---:|---:|---|
| Q7 `IMGP1152.JPG` (Favorite 3) | Muted, saturation +4, key 0, contrast −4, tables 0, 1, 2: equal to **preset 1** | the exported DCP + XMP | 1.37 | 1.38 | 1.34 | 3.56 (moderate red) |
| K-3 Mark III `IMGP9435.JPG` (firmware 2.12) | Vibrant, all settings 0, tables 1, 0, 2: **not a preset** | the camera model built from the recorded recipe | 3.56 | 4.43 | 0.93 | 23.55 (yellow) |

The Q7 result is within the range of its other Custom Images (0.97 to 1.41). The K-3 Mark III JPEG is
not one of the three presets, so it checks the tables, the lookup and the order of the stages but not
the preset records; those rest on the firmware comparison above. Its three large differences are
yellow (23.55), orange (17.10) and orange yellow (16.35), the bright saturated yellows and oranges
where the K-3 Mark III model already differs most in the colour modes
([validation](validation.md)); the other 21 patches are within 3.82 and the six greys average 0.93.

The maker note layouts come from the firmware:

- **Q7**, 10 bytes (`CrossProcessImageCoordinator_CreateImageId`): Custom Image number; saturation,
  hue, key and contrast as menu value + 4; sharpness; 0; the table of R, G and B.
- **K-3 Mark III**, 19 bytes (reader at `0x52f7f9c8`): Image Tone code; saturation, hue, key and
  contrast as signed menu values; two more bytes; the table of R, G and B; highlight and shadow
  contrast, signed as well; seven more bytes.

## Limits

- Random and the three favourites are not offered. A favourite is a recipe the camera's owner stored,
  so it is in the camera's settings and in the picture's maker note, not in the firmware.
- No K-3 II Cross Processing photograph was available, and the K-3 Mark III photograph is not a
  preset and was taken with firmware 2.12. The K-3 II and K-3 Mark III presets are verified against
  the firmware code only.
- These profiles were not rendered in Lightroom. The DCP + XMP format they use is the one measured
  there for Gold and toning ([validation](validation.md)).
- Digital filters, sharpness and noise reduction of the camera are not part of a colour profile.
