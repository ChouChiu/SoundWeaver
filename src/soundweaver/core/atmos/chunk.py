"""Decode one stretch of syncframes, in a worker process of its own.

Every piece of decoder state at a frame boundary can be rebuilt exactly: the
analysis bank's history is the core audio just before it, the JOC matrix
history is the previous frame's parameters, the synthesis bank's history is
whatever one frame of output leaves behind, and the OAMD and gain states are
snapshots the metadata pass hands over.  So a stretch decoded on its own is
sample for sample what one long run produces there.
"""

from __future__ import annotations

import ctypes
import platform
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

from soundweaver.core.i18n import set_language, t
from soundweaver.core.speakers import SpeakerLayout

from . import joc
from .adm import adm_block, pcm24
from .bitstream import BitstreamError
from .oamd import Frame, OamdDecoder, OamdState
from .obj_restore import HopFeatureExtractor
from .qmf import BANDS, DELAY, LENGTH, Analysis, Synthesis
from .render import Renderer, RendererState, joc_objects
from .sinks import RenderedFrame, container_span, speaker_feeds
from .trace import Measure, measure

FRAME = 1536
# ffmpeg's 5.1(side) order is FL FR FC LFE SL SR; JOC takes L R C Ls Rs.
CORE_CHANNELS = 6
_JOC_INPUTS = [0, 1, 2, 4, 5]
_SURROUNDS = slice(3, 5)
_LFE = 3
# joc_dmx_config_idx values this decoder handles (TS 103 420 table 47): a 5.X
# downmix, plain (0) or with Ls and Rs phase-shifted by 90 degrees (3).  The
# 7.X downmixes (1, 2, 4) need the two extra channels of the dependent
# substream, which `eac3.syncframes` does not decode.
SUPPORTED_CONFIGS = (0, 3)
_PHASE_SHIFTED = (3,)
# The encoder puts the surrounds a quarter cycle off the front channels, so a
# source panned between L and Ls shows up in the two out of phase.  In this
# QMF bank a 90-degree delay shows up as a factor of -j in every band; the
# factor here was chosen against real masters, where it brings L and Ls back
# in phase before the real-valued JOC matrix combines them.
_UNSHIFT = -1j


class AtmosError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ChunkJob:
    core: Path  # the decoded core, float WAV in ffmpeg's 5.1 order
    start: int  # first syncframe to render
    stop: int  # one past the last
    total: int  # syncframes in the stream
    joc_from: int  # syncframe of joc[0]
    joc: tuple[bytes, ...]  # JOC payloads from joc_from through stop (or the last frame)
    oamd: tuple[bytes, ...]  # OAMD payloads of [start, stop)
    oamd_state: OamdState
    gains: RendererState | None  # None at the start of the stream
    first: int  # the container's span of the stream's timeline
    last: int
    layout: SpeakerLayout  # what the speaker feeds and the trace's shares are in
    speakers: Path | None  # planar float32 (speakers, container samples) buffer to fill
    adm: Path | None  # where this stretch's ADM PCM goes
    adm_sources: tuple[int | None, ...]  # the OAMD object on each ADM track; None is silence
    raw_rate: int | None = None  # growing playback core has no WAV header
    raw_adm: Path | None = None  # planar float32 (adm_tracks, container samples) for object restoration
    extract_features: bool = False
    feature_hop: int = 512


@dataclass(frozen=True, slots=True)
class ChunkResult:
    measured: list[Measure]  # one entry per rendered frame
    clipped: int  # ADM samples clipped at full scale
    features: dict[str, np.ndarray] | None = None


class _Chunk:
    def __init__(self, job: ChunkJob, pcm: sf.SoundFile) -> None:
        self.job, self.pcm = job, pcm
        self.analysis = Analysis(len(_JOC_INPUTS))
        self.joc = joc.JocDecoder()
        self.synthesis: Synthesis | None = None
        self.objects = np.zeros((0, 0))  # rebuilt samples not yet rendered
        self.skip = 0
        self.queue: deque[tuple[int, Frame, np.ndarray]] = deque()  # (frame, metadata, LFE)
        self.renderer = Renderer.restore(job.gains, job.layout) if job.gains is not None else None
        self.oamd = OamdDecoder(job.oamd_state)
        self.measured: list[Measure] = []
        self.clipped = 0
        self.speakers = (
            np.memmap(job.speakers, dtype=np.float32, mode="r+").reshape(
                len(job.layout.channels), -1
            )
            if job.speakers is not None
            else None
        )
        self.adm = job.adm.open("wb") if job.adm is not None else None
        self.raw_adm = (
            np.memmap(job.raw_adm, dtype=np.float32, mode="r+").reshape(len(job.adm_sources), -1)
            if job.raw_adm is not None
            else None
        )
        self._extractor: HopFeatureExtractor | None = None
        self._feature_chunks: list[dict[str, np.ndarray]] = []

    def params(self, k: int) -> joc.JocFrame:
        try:
            params = joc.parse(self.job.joc[k - self.job.joc_from])
        except BitstreamError as error:
            raise AtmosError(t("atmos.bad_metadata", frame=k, error=error)) from error
        if params.dmx_config not in SUPPORTED_CONFIGS:
            raise AtmosError(t("atmos.unsupported_downmix", config=params.dmx_config))
        return params

    def read(self, k: int) -> np.ndarray:
        self.pcm.seek(k * FRAME)
        return self.pcm.read(FRAME, dtype="float32", always_2d=True).T.astype(np.float64)

    def run(self) -> ChunkResult:
        job = self.job
        if job.start > 0:
            self.warm_up(job.start - 1)
        self.skip = DELAY
        for k in range(job.start, job.stop):
            try:
                meta = self.oamd.decode(job.oamd[k - job.start])
            except BitstreamError as error:
                raise AtmosError(t("atmos.bad_metadata", frame=k, error=error)) from error
            params = self.params(k)
            core = self.read(k)
            self.queue.append((k, meta, core[_LFE]))
            self.rebuild(params, core[_JOC_INPUTS])
        if job.stop < job.total:
            self.rebuild(self.params(job.stop), self.read(job.stop)[_JOC_INPUTS])
        else:
            # Run silence through to flush the rest of the last frame out of the filter bank.
            self.rebuild(self.params(job.total - 1), np.zeros((len(_JOC_INPUTS), FRAME)))
        if self.queue:
            raise AtmosError(t("atmos.misaligned"))
        if self.adm is not None:
            self.adm.close()
        if self.speakers is not None:
            self.speakers.flush()
        if self.raw_adm is not None:
            self.raw_adm.flush()
        features = (
            {
                key: np.concatenate([c[key] for c in self._feature_chunks], axis=1)
                for key in self._feature_chunks[0]
            }
            if self._feature_chunks
            else None
        )
        return ChunkResult(self.measured, self.clipped, features)

    def warm_up(self, k: int) -> None:
        """Put every filter bank where a run from the start would have it after frame `k`."""
        history = LENGTH - BANDS
        start = k * FRAME - history
        self.pcm.seek(max(0, start))
        lead = self.pcm.read(k * FRAME - max(0, start), dtype="float32", always_2d=True)
        self.analysis.history[:, history - lead.shape[0] :] = lead.T[_JOC_INPUTS]
        if k > 0:
            self.joc.advance(self.params(k - 1))
        self.rebuild(self.params(k), self.read(k)[_JOC_INPUTS])
        self.objects = np.zeros((self.objects.shape[0], 0))

    def rebuild(self, params: joc.JocFrame, downmix: np.ndarray) -> None:
        if self.synthesis is None:
            self.synthesis = Synthesis(params.objects)
            self.objects = np.zeros((params.objects, 0))
        elif params.objects != self.objects.shape[0]:
            raise AtmosError(t("atmos.joc_object_count_changed"))
        q = self.analysis(downmix)
        if params.dmx_config in _PHASE_SHIFTED:
            q[_SURROUNDS] *= _UNSHIFT
        rebuilt = self.synthesis(self.joc.reconstruct(params, q) * params.clipgain)
        rebuilt, self.skip = rebuilt[:, self.skip :], 0
        self.objects = np.concatenate([self.objects, rebuilt], axis=1)
        while self.queue and self.objects.shape[1] >= FRAME:
            self.render(*self.queue.popleft())

    def render(self, k: int, meta: Frame, lfe: np.ndarray) -> None:
        if self.renderer is None:
            self.renderer = Renderer(self.objects.shape[0], self.job.layout)
        if len(joc_objects(meta)) != self.objects.shape[0]:
            raise AtmosError(t("atmos.object_mismatch"))
        gains = self.renderer.gains(meta, FRAME)
        job = self.job
        f = RenderedFrame(
            k, meta, gains[..., :-1], gains[..., -1], self.objects[:, :FRAME], lfe,
            container_span(k, FRAME, job.first, job.last),
        )  # fmt: skip
        self.objects = self.objects[:, FRAME:]
        self.measured.append(measure(f))
        if self.job.extract_features:
            anchored = meta.program.anchored
            dyn_rows = [o for o, index in enumerate(joc_objects(meta)) if index >= anchored]
            if dyn_rows:
                if self._extractor is None:
                    self._extractor = HopFeatureExtractor(
                        len(dyn_rows),
                        float(self.pcm.samplerate),
                        hop_samples=self.job.feature_hop,
                    )
                pick = (
                    slice(dyn_rows[0], dyn_rows[-1] + 1)
                    if len(dyn_rows) == dyn_rows[-1] - dyn_rows[0] + 1
                    else dyn_rows
                )
                dyn_audio = f.essence[pick] * f.envelope[pick]
                self._feature_chunks.append(self._extractor.process(dyn_audio))
        if f.span.start == f.span.stop:
            return
        if self.speakers is not None:
            at = k * FRAME + f.span.start - job.first
            self.speakers[:, at : at + f.span.stop - f.span.start] = speaker_feeds(
                f, job.layout.index.get("LFE")
            )
        if self.raw_adm is not None:
            at = k * FRAME + f.span.start - job.first
            self.raw_adm[:, at : at + f.span.stop - f.span.start] = adm_block(f, job.adm_sources)
        if self.adm is not None:
            data, clipped = pcm24(adm_block(f, job.adm_sources))
            self.adm.write(data)
            self.clipped += clipped


# glibc's mallopt parameters
_M_TRIM_THRESHOLD, _M_MMAP_THRESHOLD = -1, -3


def init_worker(language: str) -> None:
    """Speak the app's language, and keep freed arrays in the worker's heap.

    Every frame allocates and frees arrays of a few hundred kB; glibc maps the
    larger ones afresh and hands freed memory straight back, so a fresh worker
    took a page fault per 4 kB touched, a tenth of its time spent in the kernel.
    """
    set_language(language)
    if platform.libc_ver()[0] == "glibc":
        libc = ctypes.CDLL(None)
        libc.mallopt(_M_MMAP_THRESHOLD, 256 << 20)
        libc.mallopt(_M_TRIM_THRESHOLD, 1 << 30)


def decode_chunk(job: ChunkJob) -> ChunkResult:
    raw_format = (
        {
            "samplerate": job.raw_rate,
            "channels": CORE_CHANNELS,
            "format": "RAW",
            "subtype": "FLOAT",
            "endian": "LITTLE",
        }
        if job.raw_rate is not None else {}
    )
    with sf.SoundFile(job.core, **raw_format) as pcm:
        return _Chunk(job, pcm).run()
