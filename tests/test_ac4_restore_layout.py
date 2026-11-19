"""AC-4 role layouts must stay stable independently of ADM output."""

from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from soundweaver.core.ac4.objects import Ac4Error, _Render
from soundweaver.core.atmos.oamd import Frame, Program, Trim
from soundweaver.core.atmos.render import joc_objects


class Ac4RestoreLayoutTests(unittest.TestCase):
    def _render(self, program: Program, count: int, adm: bool = False) -> _Render:
        render = _Render.__new__(_Render)
        render.taken = 1
        render.n = 1536
        render.first_program = program
        render.first_objects = count
        render.adm_path = Path("unused.wav") if adm else None
        first = Frame(count, program, [[] for _ in range(count)])
        render.renderer = Mock(current=np.zeros((len(joc_objects(first)), 1)))
        render.tracer = Mock()
        return render

    def _check_change(self, first: Program, changed: Program, count: int) -> None:
        for adm in (False, True):
            with self.subTest(adm=adm):
                render = self._render(first, count, adm)
                frame = Frame(count, changed, [[] for _ in range(count)])
                parse = Mock()
                parse.delayed.return_value = frame
                with self.assertRaises(Ac4Error):
                    render._take(parse, 2)
                render.tracer.metadata.assert_not_called()
                render.renderer.advance.assert_not_called()
                self.assertEqual(render.taken, 1)

    def test_bed_labels_change_with_same_total(self) -> None:
        first = Program(("LFE", "L", "R"), 0, 2)
        self._check_change(first, replace(first, bed_labels=("LFE", "Ls", "Rs")), 5)

    def test_bed_to_dynamic_change_with_same_total(self) -> None:
        self._check_change(Program(("L", "R"), 0, 4), Program((), 0, 6), 6)

    def test_isf_to_dynamic_change_with_same_total(self) -> None:
        self._check_change(
            Program(("LFE",), 4, 2, (3, 1, 0, 0)), Program(("LFE",), 0, 6), 7
        )

    def test_isf_ring_geometry_change_with_same_counts(self) -> None:
        first = Program(("LFE",), 4, 2, (3, 1, 0, 0))
        self._check_change(first, replace(first, isf_rings=(1, 3, 0, 0)), 7)

    def test_dynamic_count_change_is_checked_explicitly(self) -> None:
        first = Program(("LFE",), 0, 6)
        # Even malformed metadata with unchanged Frame.object_count must fail.
        self._check_change(first, replace(first, dynamic_objects=5), 7)

    def test_same_layout_accepts_new_trim_and_presentation_details(self) -> None:
        attrs = dict(bed_labels=("LFE",), isf_objects=0, isf_rings=(), dynamic_objects=2)
        first = SimpleNamespace(**attrs, presentation_name="first")
        changed = SimpleNamespace(**attrs, presentation_name="second")
        render = self._render(first, 3)
        frame = Frame(3, changed, [[], [], []], Trim(warp=True))
        parse = Mock()
        parse.delayed.return_value = frame
        render._take(parse, 2)
        render.tracer.metadata.assert_called_once_with(1, frame)
        render.renderer.advance.assert_called_once_with(frame, 1536)
        self.assertEqual(render.taken, 2)


if __name__ == "__main__":
    unittest.main()
