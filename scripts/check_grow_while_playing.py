"""Exercise the real grow-while-playing path: AdmReadAhead decode + PreparedADM mixing.

Run: `uv run python scripts/check_grow_while_playing.py <file.m4a> [seconds]`
"""

from __future__ import annotations

import sys
import time
from contextlib import closing
from pathlib import Path
from statistics import quantiles

import numpy as np

from soundweaver.core.atmos import PreparedADM, decode_atmos
from soundweaver.core.cancel import CancellationToken
from soundweaver.core.paths import work_root
from soundweaver.core.speakers import DEFAULT_ATMOS
from soundweaver.features.monitor.buffer import AdmReadAhead
from soundweaver.features.monitor.mix import mix_adm_block


def _scratch_bytes(root: Path) -> int:
    total = 0
    for file in root.rglob("*"):
        try:
            stat = file.stat()
        except FileNotFoundError:
            continue  # a delivered segment may have just been removed
        total += getattr(stat, "st_blocks", (stat.st_size + 511) // 512) * 512
    return total


def main() -> int:
    source = Path(sys.argv[1])
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0
    rate = 48000
    token = CancellationToken()
    progress = AdmReadAhead(token, rate, 0.0)
    start = time.perf_counter()
    cpu = time.process_time()

    def decode(target: Path, publish) -> None:
        decode_atmos(source, token, lambda f: None, adm=target, on_adm_chunk=publish)

    try:
        path = progress.start(decode)
        with closing(PreparedADM(path)) as adm:
            return _consume(adm, progress, seconds, rate, start, cpu)
    finally:
        progress.close()
        deadline = time.monotonic() + 5.0
        while not progress.state()[1] and time.monotonic() < deadline:
            time.sleep(0.05)


def _consume(
    adm: PreparedADM, progress: AdmReadAhead, seconds: float, rate: int, start: float, cpu: float
) -> int:
    ready = time.perf_counter() - start
    previous: list = []
    print(f"playback ready (initial buffer and ADM reader) at {ready:.2f}s", flush=True)
    initial_blocks = {i: len(t.blocks) for i, t in enumerate(adm.tracks) if t.is_object}

    # consume like the audio callback: 100 ms blocks held to their wall-clock slot
    # while the decode keeps running, asking for the playhead the way the player
    # does and timing how far past the published edge the mix runs (that stretch
    # would be silence on the sink)
    moved = 0
    errors: list[str] = []
    gaps = 0
    mix_ms: list[float] = []
    scratch = work_root()
    peak_scratch = _scratch_bytes(scratch)
    blocks = int(seconds * 10)
    began = time.perf_counter()
    for step in range(blocks):
        played = (step + 1) * rate // 10
        due = began + (step + 1) * 0.1
        if due > time.perf_counter():
            time.sleep(due - time.perf_counter())
        progress.request(played + rate // 10)
        published = progress.state()[0]
        if played > published:
            gaps = max(gaps, played - published)
        mix_start = time.perf_counter()
        bed, objects = mix_adm_block(
            adm, DEFAULT_ATMOS, step * rate // 10, rate // 10, set(), set()
        )
        mix_ms.append((time.perf_counter() - mix_start) * 1000)
        if step % 2 == 0:
            peak_scratch = max(peak_scratch, _scratch_bytes(scratch))
        if not np.isfinite(bed).all():
            errors.append(f"non-finite mix at {step}")
        if step and objects and any(
            abs(o.x - previous[i].x) + abs(o.y - previous[i].y) > 0.02
            for i, o in enumerate(objects)
            if i < len(previous)
        ):
            moved += 1
        previous = objects
    frames, eof, error = progress.state()
    grew = {
        i: len(adm.tracks[i].blocks) - initial_blocks.get(i, 0)
        for i, t in enumerate(adm.tracks)
        if t.is_object
    }
    print(
        f"mixed {blocks} blocks, objects moved in {moved} of them, "
        f"track blocks grew {sum(grew.values())} total, "
        f"decoded {frames} frames (eof={eof}, error={error}), "
        f"worst read-ahead deficit {gaps / rate:.2f}s"
    )
    p95 = quantiles(mix_ms, n=20, method="inclusive")[-1] if len(mix_ms) > 1 else max(mix_ms, default=0)
    print(
        f"mix_p95={p95:.3f}ms parent_cpu={time.process_time() - cpu:.2f}s "
        f"scratch_peak_sampled={peak_scratch / 2**20:.1f}MiB"
    )
    for message in errors:
        print("mix error:", message)
    return 1 if error or errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
