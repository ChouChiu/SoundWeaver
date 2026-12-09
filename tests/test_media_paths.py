"""Cache reuse and output path safety shared by the media features."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

from soundweaver.core import audio, ffmpeg
from soundweaver.core.paths import atomic_output
from soundweaver.core.planning import dir_problem


class ProbeCacheTests(unittest.TestCase):
    def test_probe_reuses_the_result_for_an_unchanged_file(self) -> None:
        ffmpeg._probe_json.cache_clear()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tone.wav"
            sf.write(path, np.zeros((1600, 2), dtype=np.float32), 16000, format="WAV")
            rate = 16000
            first = audio.probe_audio(path, measure_raw_duration=False)
            with patch.object(ffmpeg.subprocess, "run", side_effect=AssertionError("no reprobe")):
                second = audio.probe_audio(path, measure_raw_duration=False)
            self.assertEqual((first.sample_rate, first.channels), (second.sample_rate, second.channels))
            self.assertEqual(rate, first.sample_rate)
        ffmpeg._probe_json.cache_clear()


class OutputPathTests(unittest.TestCase):
    def test_existing_file_ancestor_blocks_directory_creation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "file"
            file.touch()
            self.assertIsNotNone(dir_problem(file / "child" / "output"))
            self.assertIsNone(dir_problem(Path(tmp) / "new" / "output"))

    def test_atomic_output_keeps_independent_temporary_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "output.wav"
            target.write_bytes(b"original")
            neighbor = target.with_name(".output.partial.wav")
            neighbor.write_bytes(b"source")
            with atomic_output(target) as first:
                self.assertEqual(first.suffix, target.suffix)
                first.write_bytes(b"complete")
                with self.assertRaises(ValueError), atomic_output(target) as second:
                    self.assertNotEqual(first, second)
                    second.write_bytes(b"aborted")
                    raise ValueError
                self.assertFalse(second.exists())
                self.assertEqual(first.read_bytes(), b"complete")
                self.assertEqual(target.read_bytes(), b"original")
            self.assertEqual(target.read_bytes(), b"complete")
            self.assertEqual(neighbor.read_bytes(), b"source")


