# Real-time monitoring

`panel.py` joins the playlist, lyrics, room view, and meters. `player_bar.py` owns the transport controls shared by every page. The application shell connects these controls to `playback.py`.

`playback.py` owns the Qt audio device, tracks the playhead, and calls `source.py` to prepare a track off the GUI thread. `source.py` opens existing PCM or ADM files and selects the decoder for compressed audio. `buffer.py` publishes available frames. `mix.py` reads object positions, folds audio to stereo, and derives levels. These three modules have no Qt dependency.

Available PCM plays immediately after preparation. Streaming sources prepare the first half-second, then decode ahead of the playhead. Seeking beyond the published frames keeps the playhead at the requested position while the decoder catches up. When changing tracks, the engine cancels the previous load and retires its source off the GUI thread.

A-JOC feeds the leading stretch directly to the ADM file. The decode pool interleaves later metadata parses with PCM renders, limiting how many rendered stretches can be staged while playback is slow or paused. Workers can finish out of order. The writer publishes PCM in timeline order.

Run `uv run pytest tests/monitor` for the transport and buffering tests. `scripts/check_grow_while_playing.py` exercises the growing ADM with a real source and a simulated audio clock. The script reports the PCM deficit against that clock, so it works on systems without an audio device.
