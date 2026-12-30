"""Printable-area regression cases for issue #12."""
import unittest

from airprint_bridge import _pdf_fit_scale


class TestPdfScaling(unittest.TestCase):
    def test_receipt_on_letter(self):
        width, height = 375 * 600 / 72, 1186 * 600 / 72
        scale = _pdf_fit_scale(4860, 6316, width, height)
        self.assertAlmostEqual(scale, 0.639056, places=6)
        self.assertEqual(round(height * scale), 6316)
        self.assertLess(width * scale, 4860)

    def test_letter_and_small_page(self):
        self.assertAlmostEqual(_pdf_fit_scale(4860, 6316, 5100, 6600), 4860 / 5100)
        self.assertEqual(_pdf_fit_scale(4860, 6316, 1000, 2000), 1)

    def test_thermal_label_limits(self):
        for width, expected in [(949, .5), (950, .95), (1000, 1),
                                (1050, 1), (1051, .5)]:
            with self.subTest(width=width):
                self.assertEqual(_pdf_fit_scale(width, 500, 1000, 1000), expected)
        self.assertEqual(_pdf_fit_scale(1000, 700, 1000, 1000), .7)
