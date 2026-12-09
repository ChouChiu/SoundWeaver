"""Device-independent acoustic monitoring, stereo mixing, and metering."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from soundweaver.core.atmos.adm_reader import PreparedADM, adm_to_room
from soundweaver.core.codecs.av3a import VvmTimelineHeader
from soundweaver.core.speakers import SpeakerLayout

SILENCE_DB = -96.0


@dataclass(frozen=True, slots=True)
class ObjectSnapshot:
    index: int
    x: float
    y: float
    z: float
    level_db: float
    active: bool
    size: float = 0.0


def fold_matrix(channel_names: tuple[str, ...] | list[str]) -> np.ndarray:
    """Stereo fold-down matrix of shape `(len(channel_names), 2)`."""
    n = len(channel_names)
    mat = np.zeros((n, 2), dtype=np.float32)
    for i, name in enumerate(channel_names):
        if name in ("LFE", "LFE2"):
            continue
        if name == "ACN0":
            mat[i, 0] = 0.7071
            mat[i, 1] = 0.7071
            continue
        if name == "ACN1":  # Y axis (+left / -right) -> stereo difference
            mat[i, 0] = 0.7071
            mat[i, 1] = -0.7071
            continue
        if name.startswith("ACN"):
            continue
        low = name.lower()
        if name in ("C", "Cb", "Cv", "Cvr", "Cs", "Ts", "Tfc", "Tsc", "Tbc", "Bfc"):
            mat[i, 0] = 0.7071
            mat[i, 1] = 0.7071
        elif low.startswith(("l", "tl", "tf", "ts", "tb", "bf")) and "r" not in low:
            mat[i, 0] = 1.0 if name in ("L", "Lfc", "Lc", "Lv") else 0.7071
        elif low.startswith(("r", "tr", "bf")) or "r" in low:
            mat[i, 1] = 1.0 if name in ("R", "Rfc", "Rc", "Rv") else 0.7071
        else:
            mat[i, 0] = 0.5
            mat[i, 1] = 0.5
    return mat


def _peak_dbfs(peak: float) -> float:
    return max(SILENCE_DB, 20.0 * math.log10(peak)) if peak > 1e-5 else SILENCE_DB


def peaks_dbfs(block: np.ndarray) -> list[float]:
    """Per-channel peak for a non-empty frame block."""
    return [_peak_dbfs(float(peak)) for peak in np.max(np.abs(block), axis=0)]


def _audible(index: int, muted: set[int], soloed: set[int]) -> bool:
    return index not in muted and (not soloed or index in soloed)


def channel_mask(channels: int, muted: set[int], soloed: set[int]) -> np.ndarray:
    return np.fromiter(
        (_audible(i, muted, soloed) for i in range(channels)),
        dtype=np.float32,
        count=channels,
    )


def mix_adm_block(
    adm: PreparedADM,
    layout: SpeakerLayout,
    start: int,
    frames: int,
    muted: set[int],
    soloed: set[int],
) -> tuple[np.ndarray, list[ObjectSnapshot]]:
    # Probe updated axml off-thread so slow XML parses never stall the audio callback.
    adm.request_refresh()
    raw = adm.read_frames(start, frames)
    time_s = (start + frames * 0.5) / adm.sample_rate
    n_out = len(layout.channels)
    gains_mat = np.zeros((raw.shape[1], n_out), dtype=np.float32)
    objects: list[ObjectSnapshot] = []
    has_frames = raw.shape[0] > 0
    for track in adm.tracks:
        if track.is_object:
            index = len(objects)
            active = _audible(index, muted, soloed)
            point = adm.block_at(track, time_s)
            pos = (point.x, point.y, point.z) if point else (0.5, 0.5, 0.0)
            peak = float(np.max(np.abs(raw[:, track.channel_index]))) if active and has_frames else 0.0
            level = _peak_dbfs(peak) if active and has_frames else SILENCE_DB
            size = point.size_at(time_s) if point else 0.0
            objects.append(ObjectSnapshot(index, *pos, level, active, size))
        else:
            active = not soloed
        if active:
            gains_mat[track.channel_index] = adm.track_gains_at(track, time_s, layout)
    bed = raw @ gains_mat if has_frames else np.zeros((0, n_out), dtype=np.float32)
    return bed, objects


def vivid_snapshots(
    header: VvmTimelineHeader,
    row: np.ndarray,
    muted: set[int],
    soloed: set[int],
) -> list[ObjectSnapshot]:
    points = row[header.bed_channels : header.bed_channels + header.object_count]
    objects: list[ObjectSnapshot] = []
    for index, point in enumerate(points):
        x, y, z, peak = point[:4]
        position = adm_to_room(float(x), float(y), float(z))
        active = _audible(index, muted, soloed)
        level = _peak_dbfs(float(peak)) if active else SILENCE_DB
        size = max(0.0, min(float(point[5]), 1.0)) if header.fields > 5 else 0.0
        objects.append(ObjectSnapshot(index, *position, level, active, size))
    return objects


def stereo_mix(bed: np.ndarray, fold: np.ndarray, volume: float) -> np.ndarray:
    """Fold the monitored channels to the device's stereo format."""
    channels = bed.shape[1]
    if channels == 1:
        stereo = np.repeat(bed, 2, axis=1)
    elif channels > 2 and channels == fold.shape[0]:
        stereo = bed @ fold
    else:
        stereo = bed[:, :2]
    return np.clip(stereo * volume, -1.0, 1.0).astype(np.float32, copy=False)
