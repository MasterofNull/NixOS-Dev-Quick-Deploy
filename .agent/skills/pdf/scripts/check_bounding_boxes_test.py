#!/usr/bin/env python3
"""Clean-room Ouros PDF skill & layout geometry contract tests (AGPL-3.0-or-later)."""

import unittest
from pathlib import Path


def boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    """Return True if two (x0, y0, x1, y1) bounding boxes have positive-area intersection."""
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def box_within_page(box: tuple[float, float, float, float], width: float, height: float) -> bool:
    """Return True if (x0, y0, x1, y1) is well-formed and fits inside [0, width] x [0, height]."""
    x0, y0, x1, y1 = box
    return 0.0 <= x0 < x1 <= width and 0.0 <= y0 < y1 <= height


class TestOurosPdfGeometryAndSkill(unittest.TestCase):
    def test_overlap_cases(self) -> None:
        self.assertTrue(boxes_overlap((0, 0, 10, 10), (5, 5, 15, 15)))
        self.assertTrue(boxes_overlap((2, 2, 8, 8), (0, 0, 10, 10)))
        self.assertTrue(boxes_overlap((0, 0, 10, 10), (2, 2, 8, 8)))
        self.assertTrue(boxes_overlap((0, 0, 10, 10), (9.9, 9.9, 12, 12)))
        self.assertFalse(boxes_overlap((0, 0, 10, 10), (10, 0, 20, 10)))
        self.assertFalse(boxes_overlap((0, 0, 10, 10), (0, 10, 10, 20)))
        self.assertFalse(boxes_overlap((0, 0, 5, 5), (6, 6, 10, 10)))
        self.assertFalse(boxes_overlap((20, 20, 30, 30), (0, 0, 10, 10)))

    def test_page_bounds_cases(self) -> None:
        self.assertTrue(box_within_page((0, 0, 612, 792), 612, 792))
        self.assertTrue(box_within_page((72, 72, 540, 720), 612, 792))
        self.assertFalse(box_within_page((-1, 0, 10, 10), 612, 792))
        self.assertFalse(box_within_page((0, -1, 10, 10), 612, 792))
        self.assertFalse(box_within_page((0, 0, 613, 10), 612, 792))
        self.assertFalse(box_within_page((0, 0, 10, 793), 612, 792))
        self.assertFalse(box_within_page((10, 0, 10, 10), 612, 792))
        self.assertFalse(box_within_page((0, 10, 10, 10), 612, 792))
        self.assertFalse(box_within_page((20, 0, 10, 10), 612, 792))
        self.assertFalse(box_within_page((0, 20, 10, 10), 612, 792))

    def test_clean_room_skill_metadata(self) -> None:
        skill = (Path(__file__).resolve().parents[1] / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("AGPL-3.0-or-later", skill)
        self.assertIn("MasterofNull", skill)
        self.assertIn("pypdf", skill)
        self.assertIn("pdfplumber", skill)
        self.assertIn("qpdf", skill)


if __name__ == "__main__":
    unittest.main()
