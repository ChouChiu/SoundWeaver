"""Playback engine tests with a headless Qt event loop and controlled PCM sources."""

from __future__ import annotations

import os
import unittest
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import QObject, Signal
from PySide6.QtMultimedia import QAudio
from PySide6.QtWidgets import QApplication

from soundweaver.core.audio import AudioInfo
from soundweaver.core.cancel import CancellationToken
from soundweaver.core.i18n import t
from soundweaver.features.monitor.buffer import BLOCK, PlaybackBuffer
from soundweaver.features.monitor.playback import PlaybackEngine
from soundweaver.features.monitor.source import PlaybackSource


def _ready_buffer(frames: int) -> Mock:
    pcm = np.zeros((frames, 2), dtype=np.float32)
    return Mock(
        read=lambda start, count: pcm[start:start + count],
        state=lambda: (frames, True, None),
    )


class PlaybackEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_missing_audio_device_keeps_the_loaded_track_available_for_retry(self) -> None:
        engine = PlaybackEngine()
        source = PlaybackSource(AudioInfo(2, 1.0), ("L", "R"), ExitStack(), buffer=_ready_buffer(8))
        engine._source = source
        engine._total_frames = 8
        failures: list[str] = []
        engine.load_failed.connect(failures.append)
        try:
            with patch("soundweaver.features.monitor.playback.QMediaDevices.defaultAudioOutput") as device:
                device.return_value.isNull.return_value = True
                engine.play()
            self.assertEqual(failures, [t("player.no_audio_device")])
            self.assertFalse(engine.is_playing)
            self.assertIs(engine.info, source.info)
        finally:
            engine.shutdown()

    def test_unloaded_segment_is_buffering_instead_of_end_of_track(self) -> None:
        waiting, release, closed = Event(), Event(), Event()
        token = CancellationToken()
        resources = ExitStack()
        resources.callback(closed.set)
        pcm = np.zeros((BLOCK, 2), dtype=np.float32)
        chunks = iter((pcm, pcm[:0]))

        def read(_count):
            block = next(chunks)
            if not len(block):
                waiting.set()
                release.wait(2)
            return block

        progress = PlaybackBuffer(16000, 2, read, token, resources)
        engine = PlaybackEngine()
        try:
            progress.start(0)
            self.assertTrue(waiting.wait(2))
            engine._source = PlaybackSource(
                AudioInfo(2, 1), ("L", "R"), ExitStack(), buffer=progress,
            )
            engine._total_frames = 16000
            engine._playing = True
            self.assertEqual(len(engine._io.readData((BLOCK + 100) * 8)), BLOCK * 8)
            self.assertFalse(engine._io.atEnd())
            self.assertEqual(engine._io.readData(8), b"")
            self.assertEqual(engine._cursor, BLOCK)
            release.set()
            self.assertTrue(closed.wait(2))
            self.assertTrue(engine._io.atEnd())
        finally:
            release.set()
            engine.shutdown()
            progress.close()

    def test_playback_finishes_after_sink_callback_returns(self) -> None:
        class Sink(QObject):
            stateChanged = Signal(QAudio.State)

            def __init__(self, _device, _fmt, parent):
                super().__init__(parent)
                self.in_callback = False

            def start(self, io):
                self.in_callback = True
                self.pcm = io.readData(32)
                self.stateChanged.emit(QAudio.State.IdleState)
                self.in_callback = False

            def stop(self):
                pass

            def state(self):
                return QAudio.State.IdleState

        engine = PlaybackEngine()
        engine._source = PlaybackSource(
            AudioInfo(2, 2 / 48000), ("L", "R"), ExitStack(),
            buffer=_ready_buffer(2),
        )
        engine._total_frames = 2
        events = []
        engine.track_finished.connect(lambda: events.append(engine._sink.in_callback))
        try:
            with (
                patch("soundweaver.features.monitor.playback.QAudioSink", Sink),
                patch("soundweaver.features.monitor.playback.QMediaDevices.defaultAudioOutput",
                      return_value=Mock(isNull=lambda: False)),
            ):
                engine.play()
                self.assertEqual(events, [])
                self.assertEqual(len(engine._sink.pcm), 16)
                self.assertTrue(engine._io.atEnd())
                self.app.processEvents()
                self.assertEqual(events, [False])
                self.assertFalse(engine.is_playing)
        finally:
            engine.shutdown()

    def test_stopped_playback_releases_a_late_prepared_source(self) -> None:
        engine = PlaybackEngine()
        started, release, cleaned = Event(), Event(), Event()
        loaded: list[Path] = []
        engine.track_loaded.connect(lambda path, _info: loaded.append(path))

        def prepare(*_args) -> PlaybackSource:
            started.set()
            release.wait(2)
            resources = ExitStack()
            resources.callback(cleaned.set)
            return PlaybackSource(AudioInfo(2, 1.0), ("L", "R"), resources)

        try:
            with patch("soundweaver.features.monitor.playback.prepare_playback", prepare):
                engine.load(Path("old.wav"), auto_play=False)
                self.assertTrue(started.wait(2))
                engine.stop()
                release.set()
                self.assertTrue(cleaned.wait(2))
                self.app.processEvents()
                self.assertEqual(loaded, [])
        finally:
            release.set()
            engine.shutdown()

    def test_playback_engine_caches_channel_mask_between_callbacks(self) -> None:
        engine = PlaybackEngine()
        engine._source = PlaybackSource(
            AudioInfo(2, 1.0), ("L", "R"), ExitStack(),
            buffer=_ready_buffer(16),
        )
        engine._total_frames = 16
        engine._playing = True
        try:
            with patch(
                "soundweaver.features.monitor.playback.channel_mask",
                wraps=lambda c, m, s: np.ones(c, dtype=np.float32),
            ) as mock_mask:
                engine._pull_stereo(4)
                engine._pull_stereo(4)
                self.assertEqual(mock_mask.call_count, 1)
                engine.toggle_channel_mute(0)
                engine._pull_stereo(4)
                self.assertEqual(mock_mask.call_count, 2)
                engine.clear_ms()
                engine._pull_stereo(4)
                self.assertEqual(mock_mask.call_count, 3)
        finally:
            engine.shutdown()
