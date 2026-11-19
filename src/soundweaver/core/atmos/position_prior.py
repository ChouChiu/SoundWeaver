"""Whole-program position hypotheses, separate from output objects.

Metadata-only sightings survive in the inventory; only audible, sustained,
spectrally coherent dwell supplies separation priors. ``confirmed`` here means
usable as evidence, not proof of an independent studio source. Beds/ISF are
excluded by callers and never inferred from proximity to a speaker.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
from scipy.spatial import cKDTree

if TYPE_CHECKING:
    from .obj_restore import RestoreConfig, SlotFeatures


@dataclass(frozen=True, slots=True)
class PositionCandidate:
    position: tuple[float, float, float]
    observed_seconds: float
    audible_seconds: float
    longest_dwell_seconds: float
    audio_confidence: float
    confidence: float
    # Sustained, audible, spectrally coherent evidence; not a proven source.
    confirmed: bool
    # Half-open hop intervals of audible observations, not extrapolated lifetime.
    intervals: tuple[tuple[int, int], ...]
    spectrum: np.ndarray


def _index_intervals(indices: np.ndarray) -> tuple[tuple[int, int], ...]:
    if not len(indices):
        return ()
    edges = np.r_[0, np.flatnonzero(np.diff(indices) > 1) + 1, len(indices)]
    return tuple((int(indices[a]), int(indices[b - 1]) + 1)
                 for a, b in zip(edges[:-1], edges[1:], strict=True))


def collect_position_candidates(
    feats: SlotFeatures, cfg: RestoreConfig,
) -> tuple[PositionCandidate, ...]:
    """Inventory every finite sighting with spatial-bin aggregation.

    Durations count the union of hop times, not slot count. Original metadata
    keys seed even sub-hop sightings. A short visit is retained but does not
    train a template; ramp samples are subject to the same dwell checks.
    `confirmed` only marks evidence strong enough to offer to the splitter;
    a stable mix barycenter can also be confirmed until pair evidence rejects it.
    """
    m, t_len = feats.rms.shape
    radius = cfg.position_radius
    if radius <= 0 or cfg.position_min_duration_s <= 0 or cfg.position_min_dwell_s <= 0:
        raise ValueError("position radius and duration thresholds must be positive")
    if m == 0 or t_len == 0:
        return ()
    dt = feats.hop_samples / feats.sample_rate
    finite = np.all(np.isfinite(feats.pos), axis=2)
    flat_indices = np.flatnonzero(finite)
    points = feats.pos.reshape(-1, 3)[flat_indices].astype(np.float64)
    key_points = np.array(
        [(key[2], key[3], key[4]) for keys in feats.position_keys for key in keys
         if np.all(np.isfinite(key[2:5]))], dtype=np.float64,
    ).reshape(-1, 3)
    all_points = np.concatenate((points, key_points))
    if not len(all_points):
        return ()

    # Half-radius cells followed by radius-limited merging remove quantization
    # jitter across cell boundaries without comparing every pair of hops.
    quantized = np.rint(all_points / (radius * 0.5)).astype(np.int64)
    starts = np.r_[0, np.flatnonzero(np.any(quantized[1:] != quantized[:-1], axis=1)) + 1]
    lengths = np.diff(np.r_[starts, len(quantized)])
    cells, run_inverse = np.unique(quantized[starts], axis=0, return_inverse=True)
    inverse = np.repeat(run_inverse, lengths)
    counts = np.bincount(run_inverse, weights=lengths, minlength=len(cells))
    centers = np.column_stack([
        np.bincount(inverse, weights=all_points[:, ax], minlength=len(cells)) / counts
        for ax in range(3)
    ])
    tree = cKDTree(centers)
    groups = np.full(len(cells), -1, dtype=np.int32)
    n_groups = 0
    for seed in np.argsort(-counts, kind="stable"):
        if groups[seed] >= 0:
            continue
        neighbors = np.asarray(tree.query_ball_point(centers[seed], radius), dtype=int)
        free = neighbors[groups[neighbors] < 0]
        groups[free] = n_groups
        n_groups += 1
    labels = np.full((m, t_len), -1, dtype=np.int32)
    labels.flat[flat_indices] = groups[inverse[:len(points)]]
    all_labels = groups[inverse]
    sizes = np.bincount(all_labels, minlength=n_groups)
    positions = np.column_stack([
        np.bincount(all_labels, weights=all_points[:, ax], minlength=n_groups) / sizes
        for ax in range(3)
    ])

    # A real dwell on a slot is required, not a brief pass through a spatial bin.
    stable = np.zeros((m, t_len), dtype=bool)
    dwell_hops = max(2, int(np.ceil(cfg.position_min_dwell_s / dt)))
    for slot in range(m):
        row = np.where(feats.active[slot], labels[slot], -1)
        edges = np.r_[0, np.flatnonzero(row[1:] != row[:-1]) + 1, t_len]
        for start, end in zip(edges[:-1], edges[1:], strict=True):
            if row[start] >= 0 and end - start >= dwell_hops:
                stable[slot, start:end] = True

    db = 20.0 * np.log10(np.maximum(feats.rms, 1e-12))
    quality = np.clip((db - cfg.silence_db) / 18.0, 0.0, 1.0)
    observed = finite & feats.active
    audible = observed & (quality > 0.0)
    training = audible & stable
    order = np.argsort(all_labels, kind="stable")
    stops = np.r_[0, np.cumsum(sizes)]
    result: list[PositionCandidate] = []
    for i in range(n_groups):
        members = order[stops[i]:stops[i + 1]]
        members = members[members < len(points)]
        indices = flat_indices[members]
        slots, hops = np.divmod(indices, t_len)
        obs = observed[slots, hops]
        aud = audible[slots, hops]
        train = training[slots, hops]
        obs_hops = np.unique(hops[obs])
        aud_hops = np.unique(hops[aud])
        intervals = _index_intervals(aud_hops)
        longest = 0.0
        spectrum = np.zeros(feats.bark_power.shape[2], dtype=np.float32)
        audio_confidence = 0.0
        if np.any(train):
            sh, th = slots[train], hops[train]
            train_times, time_ids, time_counts = np.unique(
                th, return_inverse=True, return_counts=True,
            )
            # Duplicate times from extra slots must not inflate support.
            weight = quality[sh, th] / time_counts[time_ids]
            bands = feats.bark_power[sh, th].astype(np.float64)
            bands /= np.maximum(bands.sum(axis=1, keepdims=True), 1e-12)
            template = np.average(bands, axis=0, weights=weight)
            norm = np.linalg.norm(template)
            coherence = (bands @ template) / np.maximum(
                np.linalg.norm(bands, axis=1) * norm, 1e-12,
            )
            audio_confidence = float(np.average(coherence, weights=weight) *
                                     weight.sum() / len(train_times))
            spectrum = template.astype(np.float32)
            positions[i] = np.average(feats.pos[sh, th], axis=0, weights=weight)
            longest = max((b - a) * dt for a, b in _index_intervals(train_times))
        duration = len(aud_hops) * dt
        temporal = (0.6 * min(1.0, duration / cfg.position_min_duration_s) +
                    0.4 * min(1.0, longest / cfg.position_min_dwell_s))
        confidence = float(temporal * audio_confidence)
        confirmed = (duration >= cfg.position_min_duration_s and
                     longest >= cfg.position_min_dwell_s and
                     confidence >= cfg.position_confidence)
        result.append(PositionCandidate(
            position=tuple(float(v) for v in positions[i]),
            observed_seconds=len(obs_hops) * dt,
            audible_seconds=duration,
            longest_dwell_seconds=longest,
            audio_confidence=audio_confidence,
            confidence=confidence,
            confirmed=confirmed,
            intervals=intervals,
            spectrum=spectrum,
        ))
    return tuple(result)
