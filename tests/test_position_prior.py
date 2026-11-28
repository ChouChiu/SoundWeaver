"""Global coordinate evidence and constant-barycenter audio regression tests."""
from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np

from soundweaver.core.atmos.adm_reader import PreparedADM
from soundweaver.core.atmos.oamd import Program
from soundweaver.core.atmos.obj_restore import (
    RestoreConfig,
    SlotFeatures,
    _try_position_split,
    build_fingerprints,
    build_trajectory_keys,
    extract_slot_features,
    plan_object_restoration,
    write_restored_adm,
)
from soundweaver.core.atmos.position_prior import collect_position_candidates


def features(slots=1, hops=100, hop=480):
    bark = np.zeros((slots, hops, 24), dtype=np.float32)
    bark[..., 5] = 1
    fp = build_fingerprints(bark, np.zeros((slots, hops, 3)), np.ones((slots, hops)))
    return SlotFeatures(48000, hop, 0, bark, fp,
                        np.full((slots, hops), 0.1, dtype=np.float32),
                        np.full((slots, hops), 0.2, dtype=np.float32),
                        np.tile([0.2, 0.3, 0.4], (slots, hops, 1)).astype(np.float32),
                        np.ones((slots, hops), dtype=bool))


class PositionPriorTests(unittest.TestCase):
    def test_silent_and_subhop_sightings_remain_unconfirmed(self):
        f = features()
        f.rms[:] = 0
        f.peak[:] = 0
        f.position_keys = (((0.001, 0., 0.9, 0.8, 0.7, True),),)
        candidates = collect_position_candidates(f, RestoreConfig())
        self.assertEqual(len(candidates), 2)
        self.assertFalse(any(c.confirmed for c in candidates))
        self.assertTrue(all(c.audible_seconds == 0 for c in candidates))
        plan = plan_object_restoration(f)
        self.assertEqual(len(plan.objects), 0)
        self.assertEqual(len(plan.position_candidates), 2)

    def test_cross_slot_duration_is_union_and_returns_remain_separate(self):
        f = features(slots=20)
        f.rms[:, 30:70] = 0
        candidates = collect_position_candidates(f, RestoreConfig())
        self.assertEqual(len(candidates), 1)
        c = candidates[0]
        self.assertTrue(c.confirmed)
        self.assertAlmostEqual(c.observed_seconds, 1.0)
        self.assertAlmostEqual(c.audible_seconds, 0.6)
        self.assertEqual(c.intervals, ((0, 30), (70, 100)))
        self.assertAlmostEqual(c.longest_dwell_seconds, 0.3)

    def test_brief_visit_and_continuous_motion_are_not_fixed_anchors(self):
        f = features(hops=100)
        f.pos[0, 40:43] = [0.8, 0.8, 0.8]
        candidates = collect_position_candidates(f, RestoreConfig())
        brief = max(candidates, key=lambda c: c.position[0])
        self.assertFalse(brief.confirmed)
        self.assertAlmostEqual(brief.audible_seconds, 0.03)
        f.pos[0, :, 0] = np.linspace(0., 1., 100)
        f.pos[0, :, 1:] = [0.3, 0.4]
        self.assertFalse(any(c.confirmed for c in collect_position_candidates(f, RestoreConfig())))

    def test_quantization_jitter_and_hop_duration(self):
        cfg = RestoreConfig()
        results = []
        for hop in (384, 480, 512, 960):
            f = features(hops=round(48000 / hop), hop=hop)
            f.pos[0, ::2, 0] += 1.0 / 62.0
            c = collect_position_candidates(f, cfg)
            self.assertEqual(len(c), 1)
            self.assertTrue(c[0].confirmed)
            results.append(c[0].audible_seconds)
        self.assertLess(max(results) - min(results), .02)

    def test_same_timbre_and_unrelated_audio_do_not_split(self):
        f = features(slots=2)
        f.pos[1, :, 0] = 0.8
        cfg = RestoreConfig()
        candidates = collect_position_candidates(f, cfg)
        center = np.tile([0.5, 0.3, 0.4], (100, 1))
        self.assertIsNone(_try_position_split(center, f.active[0], f.bark_power[0],
                                             f.rms[0], .01, cfg, candidates))
        f.bark_power[1, :, 5] = 0
        f.bark_power[1, :, 18] = 1
        candidates = collect_position_candidates(f, cfg)
        unrelated = np.zeros((100, 24))
        unrelated[:, 12] = 1
        self.assertIsNone(_try_position_split(center, f.active[0], unrelated,
                                             f.rms[0], .01, cfg, candidates))

    def test_activity_end_matches_pcm_hop_boundary(self):
        pos = np.tile([.2, .3, .4], (100, 1))
        active = np.zeros(100, dtype=bool)
        active[20:40] = True
        keys = build_trajectory_keys(pos, active, (np.arange(100) + .5) * .01)
        self.assertAlmostEqual(next(k[0] for k in keys if k[5]), .2)
        self.assertAlmostEqual(keys[-1][0], .4)

    def test_constant_barycenter_uses_other_slot_templates_and_keeps_bed(self):
        sr, hop, hops = 48000, 480, 360
        n = hop * hops
        time = np.arange(n) / sr
        low = (.15 * np.sin(2 * np.pi * 220 * time)).astype(np.float32)
        high = (.15 * np.sin(2 * np.pi * 3800 * time)).astype(np.float32)
        audio = np.zeros((20, n), dtype=np.float32)
        # Earlier independent sources on different slots; later shared slot.
        audio[0, :80 * hop] = low[:80 * hop]
        audio[1, 100 * hop:180 * hop] = high[100 * hop:180 * hop]
        audio[19, 220 * hop:340 * hop] = (low + high)[220 * hop:340 * hop]
        keys = []
        positions = [(0.2, .3, .4), (0.8, .3, .4)] + [(.5, .3, .4)] * 18
        for s, p in enumerate(positions):
            ranges = {0: (0, 80), 1: (100, 180), 19: (220, 340)}
            a, b = ranges.get(s, (0, 0))
            keys.append([(0., 0., *p, a == 0 and b > 0),
                         (a * hop / sr, 0., *p, b > a),
                         (b * hop / sr, 0., *p, False)])
        cfg = RestoreConfig(hop_samples=hop)
        f = extract_slot_features(audio, keys, sr, cfg)
        plan = plan_object_restoration(f, cfg)
        self.assertEqual(plan.input_objects, 20)
        self.assertGreaterEqual(plan.splits_applied, 1)
        self.assertEqual(len(plan.objects), 2)
        disabled = plan_object_restoration(f, replace(cfg, enable_position_prior=False))
        self.assertEqual(disabled.splits_applied, 0)
        for obj in plan.objects:
            self.assertFalse(np.any(obj.active[185:215]))
            self.assertFalse(np.any(obj.active[345:]))
        bed = (.1 * np.sin(2 * np.pi * 55 * time)).astype(np.float32)
        raw = np.concatenate((bed[None], audio))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prior.wav"
            _, err = write_restored_adm(raw, [0], (), list(range(1, 21)), plan,
                                       Program(("LFE",), 0, 20), path, sr, n, cfg,
                                       remove_bed_placeholders=True)
            self.assertLess(err, 1e-6)
            prep = PreparedADM(path)
            try:
                pcm = prep.read_frames(0, n).T
                bed_index = next(t.channel_index for t in prep.tracks if t.is_lfe)
                np.testing.assert_allclose(pcm[bed_index], bed, atol=2e-7)
                rows = [pcm[t.channel_index] for t in prep.tracks if t.is_object]
                window = slice(225 * hop, 335 * hop)
                for expected in (low, high):
                    row = max(rows, key=lambda r: np.corrcoef(r[window], expected[window])[0, 1])
                    sdr = 10 * np.log10(np.sum(expected[window]**2) /
                                       np.sum((row[window] - expected[window])**2))
                    self.assertGreater(sdr, 25.0)
                np.testing.assert_allclose(pcm.sum(axis=0), raw.sum(axis=0), atol=6e-7)
            finally:
                prep.close()

    def test_low_level_mixed_pcm_is_not_dropped(self):
        sr, hop, hops = 48000, 480, 300
        n = hop * hops
        time = np.arange(n) / sr
        a = (.5 * np.sin(2 * np.pi * 220 * time)).astype(np.float32)
        b = (.5 * np.sin(2 * np.pi * 3800 * time)).astype(np.float32)
        audio = np.zeros((3, n), dtype=np.float32)
        audio[0, :50 * hop] = a[:50 * hop]
        audio[1, :50 * hop] = b[:50 * hop]
        audio[2, 70 * hop:110 * hop] = .0011 * (a + b)[70 * hop:110 * hop]
        audio[2, 190 * hop:240 * hop] = .1 * (a + b)[190 * hop:240 * hop]

        def keys(pos, segments):
            out = []
            for lo, hi in segments:
                out.append((lo * hop / sr, 0., *pos, True))
                out.append((hi * hop / sr, 0., *pos, False))
            return out or [(0., 0., *pos, False)]

        key_lists = [
            keys((.2, .3, .4), [(0, 50)]),
            keys((.8, .3, .4), [(0, 50)]),
            keys((.5, .3, .4), [(70, 110), (190, 240)]),
        ]
        cfg = RestoreConfig(hop_samples=hop)
        f = extract_slot_features(audio, key_lists, sr, cfg)
        plan = plan_object_restoration(f, cfg)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "low.wav"
            _, err = write_restored_adm(audio, (), (), list(range(3)), plan,
                                       Program((), 0, 3), path, sr, n, cfg)
            self.assertLess(err, 2e-6)
            prep = PreparedADM(path)
            try:
                pcm = prep.read_frames(0, n).T
                low = slice(70 * hop, 110 * hop)
                self.assertGreater(float(np.max(np.abs(pcm[:, low]))), 1e-4)
                np.testing.assert_allclose(pcm.sum(axis=0), audio.sum(axis=0), atol=3e-6)
            finally:
                prep.close()

    def test_high_energy_unsupported_source_blocks_split(self):
        sr, hop, hops = 48000, 480, 100
        cfg = RestoreConfig(hop_samples=hop)
        bark = np.zeros((4, hops, 24), dtype=np.float32)
        pos = np.tile([.5, .3, .4], (4, hops, 1)).astype(np.float32)
        pos[0] = [.2, .3, .4]
        pos[1] = [.8, .3, .4]
        pos[2] = [.5, .9, .9]
        pos[3, :96] = [.5, .3, .4]
        pos[3, 96:] = [.5, .9, .9]
        bark[0, :, 5] = 1
        bark[1, :, 18] = 1
        bark[2, :, 10] = 1
        bark[3, :96, 5] = .5
        bark[3, :96, 18] = .5
        bark[3, 96:, 10] = 1
        rms = np.full((4, hops), .1, dtype=np.float32)
        rms[3, 96:] = .9
        fp = build_fingerprints(bark, np.zeros((4, hops, 3)), np.ones((4, hops)))
        f = SlotFeatures(sr, hop, 0, bark, fp, rms, rms * 2, pos,
                         np.ones((4, hops), dtype=bool))
        candidates = collect_position_candidates(f, cfg)
        self.assertGreaterEqual(sum(c.confirmed for c in candidates), 3)
        cand = _try_position_split(pos[3], f.active[3], bark[3], rms[3],
                                   hop / sr, cfg, candidates)
        self.assertIsNone(cand)
