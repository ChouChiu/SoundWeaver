"""AC-4 spectral escape codes, sign order, and truncated fields."""

from __future__ import annotations

from itertools import product

import numpy as np
import pytest

from soundweaver.core.ac4.asf import ESCAPE_CODEBOOK, _read_lines
from soundweaver.core.ac4.tables import CODEBOOKS
from soundweaver.core.atmos.bitstream import BitReader, BitstreamError


def _reader(payload: str) -> BitReader:
    # Start at a non-byte-aligned position and leave the end unpadded for bounds checks.
    bits = "101" + payload
    padded = bits.ljust((len(bits) + 7) // 8 * 8, "0")
    return BitReader(int(padded, 2).to_bytes(len(padded) // 8, "big"), 3, len(bits))


def test_escape_codebook_preserves_every_pair_sign_and_extension_order() -> None:
    lengths, codes = CODEBOOKS["ASF_HCB_11"]
    payload: list[str] = []
    expected: list[int] = []
    for symbol, (length, code) in enumerate(zip(lengths, codes, strict=True)):
        magnitudes = divmod(symbol, 17)
        for signs in product((0, 1), repeat=sum(q != 0 for q in magnitudes)):
            payload.extend((f"{code:0{length}b}", "".join(map(str, signs))))
            sign_bits = iter(signs)
            for q, extra, extended in zip(magnitudes, ("00011", "1001101"), (19, 45), strict=True):
                negative = q and next(sign_bits)
                if q == 16:
                    payload.append(extra)
                    q = extended
                expected.append(-q if negative else q)
    bits = _reader("".join(payload))
    output = np.full(len(expected) + 2, -1, dtype=np.int64)
    _read_lines(bits, ESCAPE_CODEBOOK, output, 1, len(expected) + 1)
    np.testing.assert_array_equal(output, [-1, *expected, -1])
    assert bits.pos == bits.end


def test_escape_codebook_rejects_a_missing_sign_or_extension() -> None:
    lengths, codes = CODEBOOKS["ASF_HCB_11"]
    for symbol, suffix in ((1, ""), (16, "1")):
        bits = _reader(f"{codes[symbol]:0{lengths[symbol]}b}{suffix}")
        with pytest.raises(BitstreamError):
            _read_lines(bits, ESCAPE_CODEBOOK, np.empty(2, dtype=np.int64), 0, 2)


def test_unsigned_spectral_codebooks_skip_signs_for_zero_magnitudes() -> None:
    for cb, dim, radix in ((3, 4, 3), (4, 4, 3), (7, 2, 8), (8, 2, 8), (9, 2, 13), (10, 2, 13)):
        lengths, codes = CODEBOOKS[f"ASF_HCB_{cb}"]
        payload: list[str] = []
        expected: list[int] = []
        for symbol, (length, code) in enumerate(zip(lengths, codes, strict=True)):
            magnitudes = [(symbol // radix**i) % radix for i in reversed(range(dim))]
            for signs in product((0, 1), repeat=sum(q != 0 for q in magnitudes)):
                payload.extend((f"{code:0{length}b}", "".join(map(str, signs))))
                sign_bits = iter(signs)
                expected.extend(-q if q and next(sign_bits) else q for q in magnitudes)
        bits = _reader("".join(payload))
        output = np.empty(len(expected), dtype=np.int64)
        _read_lines(bits, cb, output, 0, len(output))
        np.testing.assert_array_equal(output, expected)
        assert bits.pos == bits.end


def test_short_lookahead_preserves_byte_padding_and_field_end() -> None:
    data = bytes.fromhex("fba83675b3c1")
    start, end = 11, 37
    reader = BitReader(data, start, end)
    packed = int.from_bytes(data[start // 8 : (end + 7) // 8], "big")
    byte_end = ((end + 7) // 8) * 8
    for pos in range(0, byte_end + 1):
        reader.pos = pos
        for width in range(25):
            shift = byte_end - pos - width
            aligned = packed >> shift if shift >= 0 else packed << -shift
            assert reader.peek(width) == aligned & ((1 << width) - 1)
            assert reader.pos == pos
        if pos < end:
            assert reader.read(1) == (packed >> (byte_end - pos - 1)) & 1
        else:
            with pytest.raises(BitstreamError):
                reader.read(1)
