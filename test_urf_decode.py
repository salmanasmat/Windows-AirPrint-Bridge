"""Unit tests for Apple Raster (URF) decoding in airprint_bridge.py (Issue #11)."""

import importlib.util
import os
import re
import struct
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

# Allow running URF decoding tests in minimal environments without zeroconf/pywin32
for _mod in (
    "zeroconf",
    "pywintypes",
    "win32api",
    "win32con",
    "win32gui",
    "win32print",
    "win32serviceutil",
    "win32service",
    "win32event",
    "servicemanager",
):
    if _mod not in sys.modules and importlib.util.find_spec(_mod) is None:
        sys.modules[_mod] = MagicMock()

from airprint_bridge import convert_urf_to_pdf


def _build_urf_page_header(
    width: int,
    height: int,
    dpi: int,
    bpp: int = 8,
    color_space: int = 0,
    duplex: int = 1,
    quality: int = 4,
) -> bytes:
    """Build a 32-byte Apple Raster (URF) page header per CUPS raster-stream.c."""
    hdr = bytearray(32)
    hdr[0] = bpp
    hdr[1] = color_space
    hdr[2] = duplex
    hdr[3] = quality
    struct.pack_into("!I", hdr, 12, width)
    struct.pack_into("!I", hdr, 16, height)
    struct.pack_into("!I", hdr, 20, dpi)
    return bytes(hdr)


def _encode_blank_packbits_page(height: int) -> bytes:
    """Encode ``height`` white/background scanlines using PackBits 0x80 clear-to-EOL."""
    out = bytearray()
    remaining = height
    while remaining > 0:
        repeat = min(remaining, 256)
        out.append(repeat - 1)  # line_repeat (repeat - 1 => repeat lines)
        out.append(0x80)        # fill remainder of scanline with fill_byte
        remaining -= repeat
    return bytes(out)


def _encode_solid_packbits_page(width: int, height: int, pixel: bytes) -> bytes:
    """Encode a solid-color page of ``width x height`` pixels with PackBits RLE."""
    row_encoded = bytearray()
    rem_px = width
    while rem_px > 0:
        run = min(rem_px, 128)
        row_encoded.append(run - 1)  # 0x00..0x7F => repeat pixel (code + 1) times
        row_encoded.extend(pixel)
        rem_px -= run

    out = bytearray()
    rem_rows = height
    while rem_rows > 0:
        repeat = min(rem_rows, 256)
        out.append(repeat - 1)
        out.extend(row_encoded)
        rem_rows -= repeat
    return bytes(out)


def _build_urf_file(pages: list, page_count: int = None, trailing: bytes = b"") -> bytes:
    """Build a complete UNIRAST binary payload."""
    count = len(pages) if page_count is None else page_count
    buf = bytearray(b"UNIRAST\x00")
    buf.extend(struct.pack("!I", count))
    for hdr, body in pages:
        buf.extend(hdr)
        buf.extend(body)
    buf.extend(trailing)
    return bytes(buf)


def _read_pdf_page_info(pdf_path: str):
    """Return list of (width_pt, height_pt) tuples for each page in the PDF."""
    with open(pdf_path, "rb") as f:
        raw = f.read()
    # Pillow writes /MediaBox [ 0 0 W H ] for each page
    boxes = re.findall(
        rb"/MediaBox\s*\[\s*0\s+0\s+([0-9.]+)\s+([0-9.]+)\s*\]",
        raw,
    )
    return [(float(w), float(h)) for w, h in boxes]


class TestUrfDecode(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmpdir = self._tmpdir.name

    def tearDown(self):
        self._tmpdir.cleanup()

    def _write_urf(self, name: str, payload: bytes) -> str:
        path = os.path.join(self.tmpdir, name)
        with open(path, "wb") as f:
            f.write(payload)
        return path

    def test_cups_gray_fixture_layout(self):
        """Matches cups-gray.urf header layout (4x3 @ 300 dpi, bpp=8, cs=0) from Issue #11."""
        hdr = _build_urf_page_header(width=4, height=3, dpi=300, bpp=8, color_space=0)
        # Verify exact big-endian values at offsets 8, 12, 16, 20
        self.assertEqual(struct.unpack("!IIII", hdr[8:24]), (0, 4, 3, 300))

        body = _encode_solid_packbits_page(4, 3, b"\x40")
        urf_path = self._write_urf("cups_gray.urf", _build_urf_file([(hdr, body)]))

        pdf_path = convert_urf_to_pdf(urf_path)
        self.assertTrue(pdf_path.endswith(".pdf"))
        self.assertTrue(os.path.exists(pdf_path))

        pages = _read_pdf_page_info(pdf_path)
        self.assertEqual(len(pages), 1)
        w_pt, h_pt = pages[0]
        self.assertAlmostEqual(w_pt, 4 * 72 / 300, places=2)
        self.assertAlmostEqual(h_pt, 3 * 72 / 300, places=2)

    def test_a4_300dpi_monochrome(self):
        """Reproduces HarmonyOS 7 A4 monochrome job (2480x3507 @ 300 dpi) without MemoryError."""
        hdr = _build_urf_page_header(width=2480, height=3507, dpi=300, bpp=8, color_space=0)
        body = _encode_blank_packbits_page(3507)
        urf_path = self._write_urf("a4_mono.urf", _build_urf_file([(hdr, body)]))

        pdf_path = convert_urf_to_pdf(urf_path)
        self.assertTrue(pdf_path.endswith(".pdf"))
        self.assertTrue(os.path.exists(pdf_path))

        pages = _read_pdf_page_info(pdf_path)
        self.assertEqual(len(pages), 1)
        w_pt, h_pt = pages[0]
        self.assertAlmostEqual(w_pt, 2480 * 72 / 300, delta=0.5)
        self.assertAlmostEqual(h_pt, 3507 * 72 / 300, delta=0.5)

    def test_rgb_600dpi(self):
        """Verifies non-300 DPI is read from offset 20 (not defaulted to 300)."""
        hdr = _build_urf_page_header(width=600, height=1200, dpi=600, bpp=24, color_space=1)
        body = _encode_solid_packbits_page(600, 1200, b"\x10\x20\x30")
        urf_path = self._write_urf("rgb_600.urf", _build_urf_file([(hdr, body)]))

        pdf_path = convert_urf_to_pdf(urf_path)
        self.assertTrue(pdf_path.endswith(".pdf"))
        pages = _read_pdf_page_info(pdf_path)
        self.assertEqual(len(pages), 1)
        w_pt, h_pt = pages[0]
        # At 600 dpi, 600x1200 px is 1x2 inches = 72x144 pt (would be 144x288 at 300 dpi)
        self.assertAlmostEqual(w_pt, 72.0, delta=0.5)
        self.assertAlmostEqual(h_pt, 144.0, delta=0.5)

    def test_multipage_with_trailing_bytes(self):
        """Respects header page_count=2 and ignores trailing garbage bytes."""
        p1 = (
            _build_urf_page_header(width=100, height=150, dpi=300, bpp=8, color_space=0),
            _encode_blank_packbits_page(150),
        )
        p2 = (
            _build_urf_page_header(width=100, height=150, dpi=300, bpp=8, color_space=0),
            _encode_solid_packbits_page(100, 150, b"\x80"),
        )
        # Trailing garbage that would look like a huge fake page header if parsed
        trailing = b"\x08\x00" + b"\xFF" * 62
        urf_path = self._write_urf(
            "multipage.urf",
            _build_urf_file([p1, p2], page_count=2, trailing=trailing),
        )

        pdf_path = convert_urf_to_pdf(urf_path)
        self.assertTrue(pdf_path.endswith(".pdf"))
        pages = _read_pdf_page_info(pdf_path)
        self.assertEqual(len(pages), 2)

    def test_cmyk_clear_to_white(self):
        """CMYK (cs=6, bpp=32) uses fill_byte=0x00 and converts cleanly to RGB PDF."""
        hdr = _build_urf_page_header(width=32, height=32, dpi=300, bpp=32, color_space=6)
        body = _encode_blank_packbits_page(32)
        urf_path = self._write_urf("cmyk.urf", _build_urf_file([(hdr, body)]))

        pdf_path = convert_urf_to_pdf(urf_path)
        self.assertTrue(pdf_path.endswith(".pdf"))
        self.assertTrue(os.path.exists(pdf_path))
        pages = _read_pdf_page_info(pdf_path)
        self.assertEqual(len(pages), 1)

    def test_malformed_huge_dimensions_no_memory_error(self):
        """Corrupted huge dimensions abort safely instead of raising MemoryError."""
        hdr = _build_urf_page_header(
            width=0x7FFFFFFF, height=0x7FFFFFFF, dpi=300, bpp=8, color_space=0
        )
        urf_path = self._write_urf("corrupt.urf", _build_urf_file([(hdr, b"\x00\x80")]))

        result = convert_urf_to_pdf(urf_path)
        # Falls back to original urf_path cleanly without raising MemoryError
        self.assertEqual(result, urf_path)


if __name__ == "__main__":
    unittest.main()
