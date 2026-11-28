# HANDOFF.md

This document records traps, pitfalls, edge cases, and lessons learned across development, deployment, and configuration tasks.

For features and usage, see [README.md](README.md); this file only records what README does not cover.

> **Rule for Agents:**
> 1. Check this file **before starting any new task** to avoid repeating past mistakes.
> 2. Append new findings and pitfalls encountered during tasks immediately.

---

## Pitfall Log & Lessons Learned

| Date | Category | Issue / Trap Encountered | Root Cause & Solution |
| :--- | :--- | :--- | :--- |
| 2026-11-21 | Playback | `PreparedADM` axml probing must use a raw handle opened with `buffering=0` | `BufferedReader` re-reads at the same offset hit the userspace buffer and are not invalidated by writer flushes (the PCM region is append-only and advances sequentially, so the old `_fh` remains safe). |
| 2026-11-21 | Playback | `PreparedADM.block_at` must clamp indices for lagging track references | After `refresh` rebuilds the block table, a stale externally-held `ADMTrack` paired with the new `_block_starts` goes out of bounds; consumers must re-read `reader.tracks[i]` every time. |
| 2026-11-21 | Performance | Full-tree axml re-serialization costs ~0.75 s per pass | It must be rate-limited over timeline spans (`_REFRESH_SPAN`); otherwise Atmos total decode time goes 8.5 s → 54 s. |
| 2026-11-21 | Playback | Playback thread-pool tasks are queued FIFO | Early decode tasks end up queued behind the entire parse; the "inline-render the first two segments" approach covers the ramp-up (1.5 Mbps residual 1.58 s; to squeeze further, render three segments or add a commit precondition to parse). |
| 2026-11-21 | Playback | In `ac4/objects.py`, the renderer state for the second inline-rendered segment must be taken before advancing its metadata | `_take` advances the glides; taking the state afterwards yields the post-advance state. |
| 2026-11-21 | Tooling | Measurement/verification scripts must align the consumption loop to wall-clock beats | Otherwise the "gap" numbers reflect the logical playhead, not audible gaps. |
| 2026-11-21 | Tooling | Scripts containing multiprocessing spawn cannot be run through a heredoc | `_fixup_main_from_path` cannot resolve `<stdin>`; write the script to a file with an `if __name__ == "__main__"` guard. |
| 2026-11-21 | UI | Any code touching `QFontDatabase` (e.g. the font prefetch in `ui/fonts.py`) in `src/soundweaver/__main__.py` must run after `QApplication(sys.argv)` | `@cache` also caches the empty directory, leaving the font dropdown empty for that session. |
| 2026-11-21 | Performance | The settings page probed NVENC with two real ffmpeg subprocesses inside `MainWindow.__init__` | Moved to a `Latest` background probe (`SettingsPage._environment_group` → `_show_nvenc`); startup no longer blocks (worst case was 2 × 15 s probe timeouts before first paint). |
| 2026-11-21 | Performance | `scipy.signal` must stay out of module-level imports on the startup path | It loads in ~0.45 s and startup never needs it: `ac4/decoder.py`, `ac4/acpl.py` and `features/stems/dsp/{crossover,spectral,panning}.py` import it lazily at decode time. Moving any of them back to module level puts it on `main_window → planning → project → audio → ac4` and adds ~450 ms to every launch. |
| 2026-11-21 | Performance | `QtWebEngineWidgets` is imported only when the monitor page is first shown | `monitor/panel.py` builds a `PlaceholderCanvas` and swaps in the real `WebGLMonitorWidget` in `_ensure_canvas` (function-level `webgl_view` import); offscreen runs and missing-bundle setups build `Room3DCanvas` eagerly instead, which is what tests rely on. |
| 2026-11-21 | UI | `FontList` must not call `font_names()` synchronously when the cache is cold | `functools.cache` would serialize the GUI thread behind the warm-up thread's `fc-list`; it connects to `fonts.catalog.loaded` instead, and `warm_async()` (idempotent) must be called after `QApplication`. |
| 2026-11-21 | Tooling | `measure_startup.py` runs each sample in a fresh interpreter | A QApplication cannot be rebuilt in-process; the child prints its phase JSON as the last stdout line (a qfluentwidgets banner precedes it), so the parent parses `stdout.strip().splitlines()[-1]`. |
| 2026-11-21 | Codecs | Tests that asserted "no ffprobe subprocess" must patch `soundweaver.core.ffmpeg._probe_json` | `_ffprobe_duration_rate` now delegates to the cached `ffmpeg.probe` instead of hand-rolled `mpegh.subprocess.run`; for raw `.mhas` streams ffprobe failing is the expected path (the decoder measures duration itself), so the graceful `(48000, 0.0)` default stays but is logged. |
| 2026-11-21 | UI | Output rows navigate on double-click/Enter only | `itemClicked` navigation removed: a single click must keep the row selectable; the locale caption `inputs.outputs_section` says "double-click" in all three languages. |
| 2026-11-23 | Playback | Calling `PreparedADM.refresh()` on the audio callback stalls playback during slow axml parses | Use `PreparedADM.request_refresh()` from `mix_adm_block()` to run `refresh()` off-thread with atomic `_snapshot` swap; keep synchronous `refresh()` for unit tests. |
| 2026-11-23 | Playback | `PlaybackBuffer.close()` raced with `_produce()` and closed `_cache` / `_scratch` mid-write | Defer `_cleanup_cache()` to `_produce()`'s `finally` block when `_producing` is True so in-flight writes never hit `ValueError: I/O operation on closed file`. |
| 2026-11-23 | UI | `PushSettingCard.button` and `HyperlinkButton` do not inherit `PushButton`, and `TransparentToggleToolButton` does not pass `isinstance(..., ToolButton)` | Match Qt base classes via `control.inherits("QPushButton")` / `control.inherits("QToolButton")` / `control.inherits("QLineEdit")` in `accessibility.focus_ring()` and `name_control()`. |
| 2026-11-23 | UI | `fluent.icon("edit-copy")` fell back to empty theme icons in offscreen/Windows environments | Map `"edit-copy": FluentIcon.COPY` explicitly in `ui/fluent.py:_ICONS` instead of relying on `QIcon.fromTheme`. |
| 2026-11-28 | Object restoration | Core intervals can be disjoint even when their decoded PCM spans overlap | A temporal join or global identity merge based on core intervals clipped both source tails. Remove inactive padding before linking and use the full remaining PCM intervals for both join checks. Compare the sum of restored dynamic tracks with the same elementary-stream decode. |
| 2026-11-28 | Object restoration | Decimated trajectory keys started their glides at the destination timestamps | OAMD keys begin the ramp at the source timestamp. Start each ramp at the previous retained point and interpolate the initial position at time zero after a container trim. |
| 2026-11-28 | Playback | Native read-ahead and offline restored traces cannot share a cache entry | Read-ahead publishes the stream's native objects immediately. Use the native cache namespace for read-ahead and a separately versioned key for the offline plan. Keep SciPy imports on the restoration path so native startup stays light. |
| 2026-11-28 | ADM interoperability | The tested Cavern reader rejects polar DirectSpeakers coordinates in compact ADM | Its parser accepts Cartesian axes only. Reproducible at Cavern commit `7d85d188`. The same E-AC-3 sample's Cartesian Dolby Atmos export opened successfully with 35 sources. |
| 2026-11-28 | ADM export | Matching the codec display text to `ac4` hides the restoration switch for real A-JOC inputs | The probe returns `AC-4 A-JOC`. Use the Atmos flag together with ADM export eligibility for the shared JOC and A-JOC switch. In batch planning, use each track's metadata regardless of the current panel's visibility. When verifying real exports, check planner invocation because object counts can match between modes. |

---

## Verification Commands

```bash
uv run pytest                                  # Full test suite; relevant cases auto-skip when native components are missing
uv run ruff check .                            # Lint (native/ excluded; E501/RUF001 ignored)
uv run python scripts/check_locales.py         # Three-locale consistency for locales/ + AST reference check; unused keys are errors
cd renderer && bun run check && bun run build  # Renderer type check + build
uv run python scripts/build_native.py          # Native components (requires CMake + Ninja)
uv run python scripts/measure_startup.py       # Startup phase timings offscreen (min of --repeat N)
```

- Startup smoke test: `QT_QPA_PLATFORM=offscreen timeout 12 uv run soundweaver` (the propagateSizeHints warning is normal offscreen noise). Baseline after the 2026-11-21 startup pass: import 290 ms + MainWindow 887 ms + first paint 95 ms offscreen (was 644 + 1288 + 90 ms; on a real GUI the monitor page also defers the QtWebEngine import and Chromium spawn until first visit).
- Playback latency diagnostics: `scripts/measure_atmos_latency.py <file>` (first-sound latency and staged publishing) and `scripts/check_grow_while_playing.py <file> [seconds]` (ADM growing while playing, mixed on wall-clock beats). Real samples live in `~/Downloads`: `WET - J.Y. Park AJOC 448/1500.mp4` (AC-4 A-JOC), `ac4-ajoc.ac4` (short vector), several Dolby Atmos 768 kbps m4a files (E-AC-3 JOC), and 360RA tracks.
- Scripts that use multiprocessing spawn must be written to a file with an `if __name__ == "__main__"` guard (see pitfall log above).

## Project Map

- `features/`: `source`/`batch` (`batch/service.py` Qt-free `BatchModel` + `panel.py`) organize material into a `Project`; `monitor` (`source.py`, `buffer.py`, `mix.py`, `playback.py`, `player_bar.py`, `panel.py`, `canvas_host.py`, `meters_panel.py`, `meters.py`, `playlist.py`) manages playlist, playback, and spatial monitoring; `player` (`panel.py`, `service.py`, `video_preview.py`); `tasks` manages tasks and logs. Each output feature separates Qt `panel.py` from Qt-free `service.py` / `dsp/` / `palette.py` / `pipeline.py`; features communicate only through `core.project.PlanContext`.
- `ui/`: `fluent.py`, `accessibility.py`, `layout.py`, `track_list.py`, `widgets.py`, `outputs.py`, `fonts.py`, `action_bar.py`, `settings.py`, `feature_registry.py` (output panel order), `export_workflow.py` (export pre-checks), `main_window.py`.
- `core/`: `planning.py` (planning contract), `runner.py` (task execution), `audio.py`, `ffmpeg.py`, `mp4.py`, `ttml.py`, `atmos/` (spec-compliant E-AC-3 JOC implementation), `ac4/` (spec-compliant AC-4/A-JOC implementation), `adm_bwf.py` (ADM BWF container layer), `codecs/mpegh_adm.py` (360RA object tracks).
- `core/codecs/`: worker-process protocol and container parsing — `native.py`, `mpegh.py` (`mpegh_cicp.py`, `mpegh_probe.py`), `av3a.py` (`av3a_aatf.py`, `av3a_vvm.py`, `av3a_encode.py`); `native/`: C cores for AVS3 / MPEG-H (vendored).
- `renderer/src/`: lyrics (`page/`), player (`player/`), soundfield (`soundfield/`), live monitoring (`monitor/`); shared utilities (`scene`, `gpu.ts`) in `shared/` and Chromium export pipeline in `cli/`.

## Recent Major Work (2026-11, historical main snapshots)

Some entries cover local main changes beyond the committed main integrated into the OBJ restoration branch.

**Progressive publishing of first-sound playback latency** — both object-stream paths share the same publishing chain (writer: `adm_bwf.AdmBwf.refresh` rewrites axml in place; reader: `atmos/adm_reader.PreparedADM.refresh` rate-limited probing + tear retry + `block_at` index clamping; `atmos/adm.AdmFile._REFRESH_SPAN` rate-limits re-serialization over 30 s timeline spans):

- Atmos (E-AC-3 JOC, `atmos/decoder.py`): publishes a partial timeline as soon as scanning passes the first publish window, rewrites by tier during scanning, and forces a refresh at the end. First sound 2.21 s → 0.83 s (183 s track); total decode 8.5 s → 11 s (background re-serialization, absorbed by the 6 s read-ahead throttle).
- AC-4 A-JOC (`ac4/objects.py`): the first two segments render inline and publish frame by frame, so audio flows out with rendering and covers the worker ramp-up; the axml rewrite happens **before** `on_adm_chunk` (the callback blocks on the reader-side read-ahead window; refreshing after the callback deadlocks); from the third segment on, working segments share the same delivery loop as export (the playback path previously limited to 2 in-flight segments was the total-decode bottleneck). First sound 4.36 s → 2.52 s (448 kbps) / 13.17 s → 4.12 s (1.5 Mbps); 448 total decode 36.05 s → 14.62 s; on wall-clock beats, mixing 448 has no silence gaps end-to-end, and 1.5 Mbps has a single 1.58 s gap during ramp-up.

**Earlier playback optimizations**: PlaybackBuffer producer/consumer separated file handles (audio-callback read latency p99 3.43 ms → 0.06 ms), AC-4 plain streams prefer the export-cached FLAC, ffprobe results cached by (path, mtime, size), old decode sources closed in a background thread on track switches, AV3A object telemetry keeps a persistent handle, monitor frames merge telemetry at 20 Hz + dirty-flag rendering.

**2026-11-23 Systematic Optimization Pass** (all checks green: `uv run pytest`, `uv run ruff check .`, `check_locales.py`, `cd renderer && bun run check && bun run build`, offscreen startup smoke & micro-benchmarks):

- **Performance**: Lazy `scipy.ndimage` import in `stems/dsp/panning.py` and async `PlayerPanel` NVENC probe cut `import main_window` from `369.6–403.6 ms` to `264.4 ms` (min of 3, clean `XDG_CONFIG_HOME`; `MainWindow()` `871.6 ms`, `show + first paint` `187.9 ms`, zero `scipy` on startup). `DirectSoundFileBuffer` serves `SOUNDFILE_SUFFIXES` and cached AC-4 FLACs in O(1) without scratch writes (`0` files added under `work_root()`, random seek median `0.0107 ms`, p99 `0.0261 ms`). `mix_adm_block()` uses non-blocking `PreparedADM.request_refresh()` + batched `@ gains_mat` (`median 0.0325 ms`, p99 `0.0957 ms`, max `0.7083 ms` under an 80 ms simulated XML parse). Seek reuses `QAudioSink`, WebGL `monitor/main.ts` renders on demand via `scheduleFrame()`, hidden `MonitorPage` defers meter redraws, and Settings cache clear includes `("cache", "motion", "ac4", "covers")`.
- **Architecture & Code Quality**: Relocated `video_preview.py` to `features/player/`, `playback_{source,buffer,mix}.py` to `features/monitor/{source,buffer,mix}.py`, decomposed `ui/widgets.py` (`accessibility.py`, `layout.py`, `track_list.py`), `codecs/{mpegh,av3a}.py`, `monitor/panel.py` (`canvas_host.py`, `meters_panel.py`), `batch/service.py` (`BatchModel`), shared `webglRendererName` / `runFfmpegCapture` in `renderer/`, removed dead code/re-exports/unused `@applemusic-like-lyrics/react`.
- **UI/UX, Functional & Docs/Tests**: Unlocked 360RA/MPEG-H Sound Field Video in `soundfield/panel.py`, standardized `2px` focus rings + recursive `field_label` buddy lookup, improved inline error/empty/busy states (`SourcePanel`, `PlayerBar`, `SettingsPage`, `MonitorPage`, `BatchPanel`, `ActionBar`, `TasksPage`/`TaskView`, `VideoPreview`), unified `locales/` + `README.md`, cleaned brittle test assertions, and added tests for `DirectSoundFileBuffer`, `PlaybackBuffer` close race, `ttml`, `BatchModel`, and Phase 3 UI states.

## Native Components: Status and Migration Conclusions

| Component | Location | Responsibility | Python-side Counterpart Layer |
| :--- | :--- | :--- | :--- |
| `soundweaver_av3a` | `native/av3a/av3a_worker.c` | Audio Vivid decoding (AVS3 Part 3 core) | `core/codecs/av3a.py`: stream protocol, channel mapping, AATF validation, VVM telemetry |
| `vivid_encode` | `native/av3a/vivid_encode.c` | Audio Vivid encoding (AVS3 encoding core) | `core/codecs/av3a.py`: AATF frame header, CRC, quantization already in Python |
| `soundweaver_mpegh` | `native/mpegh/soundweaver_worker.c` | MPEG-H / 360RA decoding and rendering | `core/codecs/mpegh.py`: MHAS probing, TS scanning, MP4 extraction, CICP layouts |
| `ia_mpeghd_testbench` | upstream as-is | Fallback decode entry for special MP4s | same as above |

- P1 (done): the `vivid` fallback entry was retired — deleted `vivid.c`/`vivid_wav.h`/CMake target; decoding is unified through `soundweaver_av3a` + `AV3A_DECODER_BIN`; engine registry key `"vivid"` → `"av3a"`.
- P2 (done): MPEG-H MP4 special cases consolidated — `mha1` without `mhaC` is in-stream configuration (ISO 23000-18), normalized to direct worker connection; `ia_mpeghd_testbench` now triggers only for `maei` scene-metadata boxes; fallback hits are 0 on the real library (4 360RA files). The `maei` sample is missing, so worker-side scene-metadata support cannot be verified yet.
- P3 (not recommended): Pythonizing the AVS3 decode core — the per-sample real-time budget is ~10 ms/frame, which a pure-Python bitstream core cannot meet. The ETSI/AVS bitstream semantics are already replicated in Python (OAMD/JOC/AC-4 prove feasibility); the core only justifies being native for complex frequency-domain reconstruction. If attempted, first build a `core/ac4/parallel.py`-style "spec layering + parallel frame scheduling" skeleton.
- Won't do: Pythonizing the MPEG-H 3D.codec core — upstream carries ~37 MB of C source with platform-optimized assembly; negative payoff.
- `native/` has `.gitattributes` (`native/** linguist-vendored=true`) excluding language stats; gitignore and ruff exclusions were already in place.

## Workspace Status and Next Steps

As of 2026-11-21 the previously uncommitted themes are all committed: the 2026-11-19 batch (`82db577`…`3434032`) covers streaming Atmos/AC-4 playback read-ahead, native codecs, feature/monitor/task updates, renderer action bar and locales, plus build workflow/README/test suite updates; `4727fa0` lands the gitattributes + native migration (P1/P2).

A second 2026-11-21 pass (uncommitted at the time of writing) covered, all verified green (pytest / ruff / check_locales / renderer check+build / ui_snapshots / smoke test): startup latency (NVENC probe and scipy off the GUI thread, monitor WebGL + QtWebEngine deferred to first monitor visit, font catalogue delivered via signal; 2.02 s → 1.27 s offscreen), real bug fixes (`_ffprobe_duration_rate` delegation, `PreparedADM` leak in the soundfield service, monitor outline `LineMaterial.resolution` on resize), UX fixes (Esc cancels a running task before leaving the fullscreen monitor, playlist drops filter non-audio, double-click output navigation, empty states for track lists and the playlist, focus rings, cache clear moved to a background task), dead-code and defensive cleanups (av3a `target_order` plumbing, `NativePcmStream.remap`, unused re-exports and fields, `_rates` → public `rates`, one shared AC-4 "no frames" helper, shared `start_dir` / `saved_atmos_layout` / `cicp_items` / base-class frame-size guard), renderer consolidation (`gpuName` in shared, `decode` routed through the exported `ffmpeg` helper, dead TS exports, stale `@applemusic-like-lyrics/react` dependency removed), and README/locale copy fixes (broken HANDOFF link, 13 layouts, missing sections for the monitor page / multichannel exports / AV3A encode / previews / settings, 彩現→渲染 and similar terminology unification).

Object restoration (`obj restore`, `506457d`) was shelved from main in `7505d20`; that work lives on the `codex/obj-restore` branch.

Audited but deliberately not done (re-visit only with a reason): merging the two 22.2 channel-remap sites (they permute different axes; a helper hides more than it saves); unifying `PlaybackBuffer` and `AdmReadAhead` producers (freshly tuned playback code — see the pitfalls above); merging the three frozen-resource (`_MEIPASS`) resolvers (their fallback semantics differ); merging `mp4.iter_boxes` with `find_mp4_moov` (bytes vs handle input domains); the two block-wise WAV writers (different subtypes and headers); lazy page construction for output panels (the nav needs widgets up front; `output_panels` remains the biggest single construction cost at ~0.37 s). Candidate directions (unscheduled): squeeze the AC-4 ramp-up residual 1.58 s further (render three segments or add a parse commit precondition); worker-side `maei` scene-metadata support awaits real samples.
