"""Compare firmware_color_studio.k3ii_engine with K-3 II v1.12 firmware routines in Unicorn.

Usage:
    python tools/k3ii/check_port.py <fwdc230b.bin_or_decoded.bin>

Accepts either the original PENTAX K-3 II v1.12 update binary (`fwdc230b.bin`,
decoded in memory via its documented three-region 32-bit XOR transform) or an
already-decoded image (`decoded.bin`), runs the original ARM Cortex-A9 routines,
and compares CC0, YC, gamma curves, and NEON expanded curves against K3IIEngine.
Needs unicorn.
"""

from __future__ import annotations

import hashlib
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_MODE_ARM, Uc
from unicorn import arm_const as arm

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from firmware_color_studio.k3ii_engine import K3IIEngine

FIRMWARE_SIZE = 0x100F000
SECONDARY_BASE = 0x1000000
FIRMWARE_SHA256 = "a33485f351019960192891ef69ddc5d4904ef9e298671d9d9955679e4c901a9a"
DECODED_SIZE = 16_838_656
DECODED_SHA256 = "1b87bf35b290e4b4e8910beb4055c34f97504b65e249ad65e5ccc0402bd14cfc"

BASE = 0x02000000
STARTUP_COPY = (0x02000288, 0x020002A0)
AEABI_ATEXIT = 0x0271248C
STATIC_CTORS = (0x02979714, 0x02979864, 0x0297AA9C, 0x0297BCC0, 0x024DE1F4)
INIT_PROFILE_TABLE = 0x024DBC14
FILL_PROFILES = 0x024DABD8
DESC_BASE = 0x404828E4
DESC_STRIDE = 0xDC

CALC_CC0 = 0x024C2598
CALC_YC = 0x024C255C
CALC_TONE = 0x024DDAB8
EXPAND_TONE = 0x024DC910

PROFILE_TO_DESC = {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 8, 6: 9, 7: 10, 8: 5, 10: 6}

XOR_BLOCK = struct.Struct("<32I")
XOR_IV = struct.Struct("<4I")
XOR_REGIONS = (
    (0, 0x100, 0, 0x100),
    (0, 0x100, 0x200, SECONDARY_BASE - 0x200),
    (SECONDARY_BASE, 0, 0x80, FIRMWARE_SIZE - SECONDARY_BASE - 0x80),
)


def _decode_xor(data: bytes) -> bytearray:
    buf = bytearray(data)
    for base, iv_offset, start, length in XOR_REGIONS:
        iv = XOR_IV.unpack_from(buf, base + iv_offset)
        a = iv[0] + ~iv[2]
        b = iv[1] + ~iv[3]
        terms = (a, b, ~a, ~b)
        key = tuple(term + delta - 1 for word in iv for delta in (word, -word) for term in terms)
        for rel in range(start, start + length, XOR_BLOCK.size):
            off = base + rel
            words = XOR_BLOCK.unpack_from(buf, off)
            XOR_BLOCK.pack_into(buf, off, *(w ^ ((m - rel) & 0xFFFFFFFF) for w, m in zip(words, key)))
    return buf


def _load_decoded(path: Path) -> bytes:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if len(raw) == DECODED_SIZE and digest == DECODED_SHA256:
        return raw
    if len(raw) == FIRMWARE_SIZE and digest == FIRMWARE_SHA256:
        decoded = bytes(_decode_xor(raw))
        if hashlib.sha256(decoded).hexdigest() != DECODED_SHA256:
            raise ValueError("decoded firmware SHA-256 mismatch")
        return decoded
    raise ValueError(f"{path}: expected PENTAX K-3 II v1.12 fwdc230b.bin or decoded.bin")


class _K3IIEmu:
    STOP = 0x103FF000
    SP = 0x103FE000
    CC_OBJ = 0x10020000
    TONE_OBJ = 0x10040000
    RECIPE = 0x10070000
    CONTEXT = 0x10080000
    PACKED = 0x10090000
    PROFILES = 0x100A0000

    def __init__(self, image: bytes):
        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_A9)
        for base, size in ((BASE, 0x01000000), (0x10000000, 0x00400000),
                           (0x20000000, 0x00100000), (0x40300000, 0x00300000)):
            vm.mem_map(base, size)
        vm.mem_write(BASE, image[:0x01000000])
        vm.mem_write(AEABI_ATEXIT, struct.pack("<I", 0xE12FFF1E))
        vm.mem_write(self.STOP, struct.pack("<I", 0xE1A00000))
        vm.reg_write(arm.UC_ARM_REG_CPSR, 0xD3)
        vm.reg_write(arm.UC_ARM_REG_C1_C0_2, 0xF00000)
        vm.reg_write(arm.UC_ARM_REG_FPEXC, 0x40000000)
        self.vm = vm
        self._call(STARTUP_COPY[0], until=STARTUP_COPY[1])
        for ctor in STATIC_CTORS:
            self._call(ctor)
        self._call(INIT_PROFILE_TABLE)
        self._call(FILL_PROFILES, self.PROFILES)

    def _call(self, entry: int, *args: int, until: int | None = None) -> int:
        vm = self.vm
        stop = self.STOP if until is None else until
        vm.reg_write(arm.UC_ARM_REG_SP, self.SP)
        vm.reg_write(arm.UC_ARM_REG_LR, stop)
        for index, value in enumerate(args[:4]):
            vm.reg_write(getattr(arm, f"UC_ARM_REG_R{index}"), value & 0xFFFFFFFF)
        vm.emu_start(entry, stop, count=400_000)
        if vm.reg_read(arm.UC_ARM_REG_PC) != stop:
            raise RuntimeError(f"emulator did not stop at {stop:#x}")
        return vm.reg_read(arm.UC_ARM_REG_R0)

    def read_mem(self, address: int, count: int, fmt: str) -> list[int]:
        size = struct.calcsize(f"<{count}{fmt}")
        return list(struct.unpack(f"<{count}{fmt}", self.vm.mem_read(address, size)))

    def run_case(self, number: int, eff: dict[str, int], adobe_rgb: bool, hc: bool, gain: int):
        vm = self.vm
        desc_addr = DESC_BASE + PROFILE_TO_DESC[number] * DESC_STRIDE
        vm.mem_write(self.CC_OBJ, b"\0" * 0x240)
        vm.mem_write(self.CC_OBJ + 0x1FC, bytes([1 if adobe_rgb else 0]))
        vm.mem_write(self.CC_OBJ + 0x210, struct.pack("<2H", 256, 2))
        sat_index = 0 if number == 10 else eff["saturation"] + 4
        self._call(CALC_CC0, self.CC_OBJ, desc_addr, sat_index)
        cc0 = self.read_mem(self.CC_OBJ + 0xC, 9, "h")
        self._call(CALC_YC, self.CC_OBJ, desc_addr, eff["hue"] + 4)
        yc = self.read_mem(self.CC_OBJ + 0x24, 9, "h")

        vm.mem_write(self.TONE_OBJ + 0x18A18, struct.pack("<I", self.RECIPE))
        vm.mem_write(self.TONE_OBJ + 0x18A0C, struct.pack("<I", self.CONTEXT))
        vm.mem_write(self.TONE_OBJ + 0x18A58, struct.pack("<I", 0xFFFFFFFF))
        vm.mem_write(self.RECIPE + 0x44, struct.pack("<I", number))
        vm.mem_write(self.RECIPE + 0x0C, struct.pack("<I", 4 + eff["contrast"]))
        vm.mem_write(self.RECIPE + 0x84, struct.pack("<I", 4 + eff["key"]))
        vm.mem_write(self.RECIPE + 0x88, struct.pack("<I", 4 + eff["highlight"]))
        vm.mem_write(self.RECIPE + 0x8C, struct.pack("<I", 4 + eff["shadow"]))
        vm.mem_write(self.RECIPE + 0x90, bytes([1]))
        vm.mem_write(self.RECIPE + 0x73, bytes([1 if hc else 0]))
        vm.mem_write(self.CONTEXT + 0x7A74, struct.pack("<I", gain))
        self._call(CALC_TONE, self.TONE_OBJ)
        gamma = self.read_mem(self.TONE_OBJ + 8, 256, "H")
        self._call(EXPAND_TONE, 0, self.TONE_OBJ + 8, self.PACKED)
        expanded = self.read_mem(self.PACKED, 1280, "H")
        return cc0, yc, gamma, expanded


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python tools/k3ii/check_port.py <fwdc230b.bin_or_decoded.bin>", file=sys.stderr)
        return 2
    emu = _K3IIEmu(_load_decoded(Path(sys.argv[1])))
    engine = K3IIEngine.load()
    total = 0
    bad = 0

    for mode, entry in engine.modes.items():
        number = entry["number"]
        factory = engine.factory_settings(mode)
        cases = [({**factory}, space, hc, gain)
                 for space in (False, True)
                 for hc in (False, True)
                 for gain in (0x2000, 0x1000, 0x4000)]
        rules = entry["sliders"]
        for slider in ("saturation", "hue"):
            if rules[slider] == "slider":
                for val in range(-4, 5):
                    cases.append(({slider: val}, False, False, 0x2000))
                    if slider == "saturation":
                        cases.append(({slider: val}, True, False, 0x2000))
        if any(rules[k] == "slider" for k in ("key", "contrast", "highlight", "shadow")):
            for slider in ("key", "contrast", "highlight", "shadow"):
                for val in (-4, -1, 0, 1, 4):
                    cases.append(({slider: val}, False, False, 0x2000))
                    cases.append(({slider: val}, False, True, 0x2000))
        if mode == "natural":
            for key in (-4, 0, 4):
                for contrast in (-4, 0, 4):
                    for hi in (-4, 0, 4):
                        for sh in (-4, 0, 4):
                            cases.append(({"key": key, "contrast": contrast, "highlight": hi, "shadow": sh}, False, False, 0x2000))

        for raw_sliders, adobe_rgb, hc, gain in cases:
            sliders = {k: raw_sliders.get(k, 0) for k in ("saturation", "hue", "key", "contrast", "highlight", "shadow")}
            eff = engine.settings(mode, **sliders)
            total += 1
            e_cc0, e_yc, e_gamma, e_exp = emu.run_case(number, eff, adobe_rgb, hc, gain)
            p_cc0 = engine.cc0(mode, sliders["saturation"], adobe_rgb=adobe_rgb)
            p_yc = engine.yc(mode, sliders["hue"])
            p_gamma = engine.gamma(mode, sliders["key"], sliders["contrast"], sliders["highlight"], sliders["shadow"],
                                   highlight_correction=hc, exposure_gain=gain)
            p_exp = engine.expand_gamma(p_gamma)
            if (p_cc0, p_yc, p_gamma, p_exp) != (e_cc0, e_yc, e_gamma, e_exp):
                bad += 1
                print(f"MISMATCH {mode} {sliders} adobe={adobe_rgb} hc={hc} gain={gain:#x}")
    print(f"K-3 II firmware port check: {total - bad}/{total} cases identical across 10 modes")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
