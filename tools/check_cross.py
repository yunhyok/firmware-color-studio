"""Compare the Cross Processing presets with the cameras' original firmware code.

usage: check_cross.py k3iii DECODED_RTOS HARNESS_TOOLS [--output JSON]
       check_cross.py k3ii DECODED_IMAGE HARNESS_TOOLS [--output JSON]
       check_cross.py q7 FIRMWARE MEMORY_IMAGE [--output JSON]

HARNESS_TOOLS is the tools directory of the camera's analysis repository at the revision in the
pack manifest (k3iii_tuning_emulator.py or k3ii_tuning_emulator.py); the Q7 uses tools/q7/emu.py
and the memory image written by tools/q7/unpack.py.  The camera's own code selects each preset
and makes the colour matrix, the YC matrix, the toning offset and the tone curves; every value is
compared with firmware_color_studio.cross, for sRGB and AdobeRGB.  With --output the firmware's
values are stored under the camera's name; tests/test_cross.py reads them.  Needs unicorn.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.dont_write_bytecode = True
from firmware_color_studio import cross, profiles

SPACES = ("srgb", "adobergb")


def digest(values):
    return sha256(np.asarray(values, dtype="<u2").tobytes()).hexdigest()


def same(actual, expected, label):
    if not np.array_equal(np.asarray(actual), np.asarray(expected)):
        raise AssertionError(f"{label}: the firmware gives {np.asarray(actual).ravel()[:12]}, the model {np.asarray(expected).ravel()[:12]}")


def model(camera_id, index, space):
    recipe = profiles.default_recipe(cross.MODES[index], camera_id)
    recipe["color_space"] = space
    return profiles.camera_for_recipe(recipe)


def data(camera_id):
    directory = profiles._pack(camera_id).directory
    return json.loads((directory / "cross-processing.json").read_text(encoding="utf-8"))


def case(index, space, camera, cc0, yc, offset, curves, **more):
    """One firmware result, after it was found equal to the model's `camera`."""
    same(cc0, camera.cc0.ravel(), f"preset {index + 1} {space}: colour matrix")
    same(yc, camera.yc.ravel(), f"preset {index + 1} {space}: YC matrix")
    same(offset, camera.chroma_offset, f"preset {index + 1} {space}: toning offset")
    same(curves, camera.curves, f"preset {index + 1} {space}: channel curves")
    return {"preset": index + 1, "space": space, "cc0": [int(v) for v in cc0], "yc": [float(v) for v in yc],
            "chroma_offset": [float(v) for v in offset], "curves_u16_sha256": digest(curves), **more}


def k3iii(decoded, harness):
    sys.path.insert(0, str(harness))
    import k3iii_tuning_emulator as fw
    flags, pointers, select, dispatch, selection = (0x82BC, 0x82BD, 0x82C8), 0x54561AE0, 0x5313DE2C, 0x53126D64, 0x3AB04
    rtos = fw.load_rtos(Path(decoded))
    stored = data("pentax-k3iii")
    assert stored["firmware"]["rtos_sha256"] == fw.RTOS_SHA256
    addresses = fw.read_table(rtos, pointers, 3, "I")
    assert [hex(a) for a in addresses] == [row["address"] for row in stored["provenance"]["tables"]]
    same([fw.read_table(rtos, a, 256, "H") for a in addresses], stored["tables"], "tone tables")
    cases = []
    for index, preset in enumerate(stored["presets"]):
        for space in SPACES:
            tuning = fw.StillTuning(rtos)
            e = tuning.e
            for offset in flags:                          # Cross Processing selected, preset rather than random
                e.w8(tuning.info + offset, 1)
            records = []
            e.watch[dispatch] = lambda em: em.w8(tuning.shooting_info + selection, preset["record"]["selection_code"])
            e.watch[select] = lambda em: records.append(bytes(em.read(em.r32(em.reg("r0") + 0x34), 32)))
            result = tuning.make(fw.MODES["cross-processing"], adobe_rgb=space == "adobergb")
            assert not result.asserts, result.asserts
            assert list(struct.unpack("<14H", records[0][:28])) == preset["record"]["u16"]
            assert list(records[0][28:]) == preset["record"]["bytes_28_31"]
            reg = result.registers
            assert reg.cc0_decimal_point == 1 and reg.cc1_control == 0 and not reg.chroma_fixed and np.all(reg.tone_table == 4096)
            camera = model("pentax-k3iii", index, space)
            same(reg.csp_offset, camera.csp_offset, "chroma suppression offset")
            same(reg.csp_gain, camera.csp_gain, "chroma suppression gain")
            same(reg.csp_border, camera.csp_border, "chroma suppression border")
            # The harness names the register blocks of physical R, G and B "rgb", "r" and "g" (tools/verify_gold.py).
            cases.append(case(index, space, camera, reg.cc0.ravel(), reg.yc.ravel(), reg.ycof[1:],
                              [reg.gamma_table(key) for key in ("rgb", "r", "g")]))
    return {"firmware": stored["firmware"], "harness": "k3iii_tuning_emulator.py", "cases": cases,
            "scope": "whole still tuning routine (Make) with the preset selected in the shooting information; "
                     "final hardware gamma tables of R, G and B"}


def k3ii(decoded, harness):
    sys.path.insert(0, str(harness))
    import unicorn
    import k3ii_tuning_emulator as fw
    coordinator, constructor, set_active, select = 0x40481AE0, 0x024D897C, 0x024E2414, 0x024D9184
    pick_descriptor, setup_matrix, toning, split, pointers = 0x024BB1F0, 0x024C2774, 0x024DE628, 0x024DD6D4, 0x4040BA60
    this, aux, mode_object, toning_object, toning_out = 0x10100000, 0x10110000, 0x10120000, 0x10130000, 0x10138000
    stored = data("pentax-k3ii")
    assert stored["firmware"]["decoded_sha256"] == fw.DECODED_SHA256
    image = fw.load_decoded(decoded)
    muted = profiles._pack("pentax-k3ii").engine.modes["muted"]
    cases = []
    for index, preset in enumerate(stored["presets"]):
        e = fw.StillTuning(image)                         # a fresh machine: the curve routines leave state behind
        vm = e.vm
        e._call(constructor, coordinator)
        vm.mem_write(0x4040BA5C, bytes([1]))
        vm.mem_write(0x4040FAD4, bytes([1]))
        # The selection routine first seeds the random preset from the clock; that block is skipped.
        vm.hook_add(unicorn.UC_HOOK_CODE, lambda uc, *_: uc.reg_write(fw.arm.UC_ARM_REG_PC, 0x024D91B4), begin=0x024D9194, end=0x024D9194)
        e._call(set_active, coordinator, 1)
        addresses = e.read_mem(pointers, 3, "I")
        assert [hex(a) for a in addresses] == [row["address"] for row in stored["provenance"]["tables"]]
        same([e.read_mem(a, 256, "H") for a in addresses], stored["tables"], "tone tables")
        e.make(9)                                         # the recipe and context of a Cross Processing shot
        vm.mem_write(e.RECIPE + 0xC0, struct.pack("<I", index + 1))
        e._call(select, coordinator, index + 1, e.RECIPE, e.CONTEXT)
        record = bytes(vm.mem_read(e.read_u32(coordinator + 0x14C), 32))
        assert list(struct.unpack("<7I", record[:28])) == preset["record"]["u32"] and list(record[28:]) == preset["record"]["bytes_28_31"]
        assert e.read_u32(e.RECIPE + 0x44) == muted["number"]
        vm.mem_write(e.TONE_OBJ + 0x18A58, bytes([255]) * 4)        # forget the cached common curve
        e._call(fw.CALC_TONE, e.TONE_OBJ)
        e._call(split, e.TONE_OBJ)
        curves = [e.read_mem(e.TONE_OBJ + 0x1820C + 512 * channel, 256, "H") for channel in range(3)]
        for space in SPACES:
            for base, size in ((this, 0x10000), (aux, 0x10000), (mode_object, 0x10000), (toning_object, 0x8000), (toning_out, 0x1000)):
                vm.mem_write(base, bytes(size))
            vm.mem_write(e.SP, struct.pack("<I", mode_object))
            e._call(pick_descriptor, this, e.RECIPE, 0, aux)         # the still path's choice of colour descriptor
            assert (e.read_u32(mode_object + 0x24) - fw.DESC_BASE) // fw.DESC_STRIDE == muted["descriptor_index"]
            saturation, tone = e.read_u32(e.RECIPE + 0x10), e.read_u32(e.RECIPE + 0x14)
            vm.mem_write(e.CC_OBJ, bytes(0x240))
            vm.mem_write(e.CC_OBJ + 0x1FC, bytes([space == "adobergb"]))
            vm.mem_write(e.CC_OBJ + 0x210, struct.pack("<2H", 256, 2))
            e._call(setup_matrix, e.CC_OBJ, saturation | tone << 8, mode_object)
            vm.mem_write(toning_object + 0x20, struct.pack("<I", toning_out))
            vm.mem_write(toning_object + 0x18, bytes([space == "adobergb"]))
            e._call(toning, toning_object, tone, mode_object)
            words = e.read_mem(toning_object + 0xC, 4, "h")
            cases.append(case(index, space, model("pentax-k3ii", index, space), e.read_mem(e.CC_OBJ + 0xC, 9, "h"),
                              np.array(e.read_mem(e.CC_OBJ + 0x24, 9, "h")) / 16, np.array(words[:2]) / 16, curves,
                              toning_words=list(words)))
    return {"firmware": stored["firmware"], "harness": "k3ii_tuning_emulator.py", "cases": cases,
            "scope": "preset selection, then the still path's descriptor choice, colour matrix, toning and "
                     "channel curve routines on synthetic objects; YC and toning in the model's units (firmware / 16)"}


def q7(firmware, image):
    sys.path.insert(0, str(ROOT / "tools/q7"))
    from emu import Emulator, physical
    stored = data("pentax-q7")
    assert stored["firmware"]["sha256"] == sha256(Path(firmware).read_bytes()).hexdigest()
    e = Emulator(firmware, image)
    for address in (0x800D9AC8, 0x80B0106C):              # _tx_counter_get and srand (random preset only): return 0
        e.uc.mem_write(physical(address), struct.pack("<2I", 0x03E00008, 0x00001021))
    addresses = e.image.values("arnpcwCrossProcessToneTableIndex", "I", 3)
    assert [hex(a) for a in addresses] == [row["address"] for row in stored["provenance"]["tables"]]
    same([e.image.read(a, "H", 4096) for a in addresses], stored["tables"], "tone tables")
    settings, out_a, out_b, out6 = e.alloc(0x400), e.alloc(0x40), e.alloc(0x40), e.alloc(108)
    descriptor, lut = e.alloc(0x2000), e.alloc(0x19C0)
    tables = [e.alloc(0x2100) for _ in range(4)]
    muted = profiles._pack("pentax-q7").engine.modes["muted"]
    cases = []
    for index, preset in enumerate(stored["presets"]):
        record = preset["record"]
        assert list(e.image.values(record["symbol"], "B", 16)) == record["u8"]
        assert list(e.image.values(record["symbol"], "I", 7)[4:]) == record["u32_16_27"]
        for space in SPACES:
            e.write(settings, "1024x")
            e.write(settings + 0x34, "9B", 9, 4, 4, 4, 4, 4, 0, 4, 0)       # Cross Processing, every setting at its centre
            e.write(settings + 0x40, "B", index + 1)
            for offset in (0x164, 0x174, 0x178):                             # nominal exposure, ratio and gain
                e.write(settings + offset, "I", 0x2000)
            e.write(settings + 0x1FC, "I", space == "adobergb")
            e.write(settings + 0x200, "I", 2)
            e.call("CrossProcessImageCoordinator_CreateImageId", index + 1, settings, 0, 1)
            assert e.read(settings + 0x34, "B")[0] == muted["id"]
            e.call("ColorMatchingService_MakeColorMatrix", settings, 0, out_a, out_b, out6)
            six = [list(e.read(out6 + 18 * i, "9h")) for i in range(6)]
            assert all(matrix == six[0] for matrix in six) and list(e.read(out_a + 0x18, "9h")) == [256, 0, 0, 0, 256, 0, 0, 0, 256]
            e.call("GammaCorrectionService_SetupGammaCorrectionData", settings, 0, descriptor, *tables)
            e.call("ColorMatchingService_MakeColorReproductionLutParam", settings, 0, lut, out6, *tables)
            camera = model("pentax-q7", index, space)
            grid = np.array(e.read(lut + 0x18, "2187H")).reshape(9, 9, 9, 3)
            same(e.read(tables[3], "4096H"), camera.table[0], "basic gamma")
            same(grid, camera.table[1], f"preset {index + 1} {space}: 9 x 9 x 9 table")
            cases.append(case(index, space, camera, six[0], np.array(e.read(out_b + 0x18, "9h")) / 8,
                              [(value - 0x800) / 4 for value in e.read(out_b + 0x2A, "2H")],
                              [e.read(table, "4096H") for table in tables[:3]], table_u16_sha256=digest(grid)))
    return {"firmware": stored["firmware"], "harness": "tools/q7/emu.py", "cases": cases,
            "scope": "CrossProcessImageCoordinator_CreateImageId, then the colour matrix, gamma and "
                     "three-dimensional table routines; YC in the model's units (firmware / 8)"}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("camera", choices=("k3iii", "k3ii", "q7"))
    parser.add_argument("firmware", type=Path)
    parser.add_argument("support", type=Path, help="harness tools directory (K-3 II, K-3 III) or memory image (Q7)")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run without -O so the comparisons stay active.")
    result = {"k3iii": k3iii, "k3ii": k3ii, "q7": q7}[args.camera](args.firmware, args.support)
    print(f'{args.camera}: {len(result["cases"])} preset and colour space combinations identical to the firmware')
    if args.output:
        record = json.loads(args.output.read_text(encoding="utf-8")) if args.output.exists() else {}
        record["pentax-" + args.camera] = result
        args.output.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
