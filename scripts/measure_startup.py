"""Measure SoundWeaver offscreen startup phase timings across fresh subprocesses."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from statistics import median

_PROBE_SCRIPT = """
import json, sys, time
t0 = time.perf_counter()
cpu0 = time.process_time()
from PySide6.QtWidgets import QApplication
app = QApplication([])
t1 = time.perf_counter()
from soundweaver.ui.main_window import MainWindow
t2 = time.perf_counter()
win = MainWindow()
t3 = time.perf_counter()
win.show()
app.processEvents()
t4 = time.perf_counter()
cpu_ms = round(1000 * (time.process_time() - cpu0), 1)
try:
    import resource
except ImportError:
    peak_rss_mib = None
else:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_rss_mib = round(rss / (1024**2 if sys.platform == "darwin" else 1024), 1)
print(json.dumps({
    "qapp_ms": round(1000 * (t1 - t0), 1),
    "import_mw_ms": round(1000 * (t2 - t1), 1),
    "init_mw_ms": round(1000 * (t3 - t2), 1),
    "show_ms": round(1000 * (t4 - t3), 1),
    "total_ms": round(1000 * (t4 - t0), 1),
    "cpu_ms": cpu_ms,
    "peak_rss_mib": peak_rss_mib,
    "scipy": "scipy" in sys.modules,
    "webengine": any("WebEngine" in name for name in sys.modules),
}))
"""


def run_sample() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as config_home:
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["XDG_CONFIG_HOME"] = config_home
        proc = subprocess.run(
            [sys.executable, "-c", _PROBE_SCRIPT],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
    lines = proc.stdout.strip().splitlines()
    return json.loads(lines[-1])


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure offscreen startup phase timings.")
    parser.add_argument("--repeat", type=int, default=3, help="Number of fresh interpreter runs")
    args = parser.parse_args()

    samples = [run_sample() for _ in range(max(1, args.repeat))]
    metrics = ("qapp_ms", "import_mw_ms", "init_mw_ms", "show_ms", "total_ms", "cpu_ms", "peak_rss_mib")
    values = {key: [float(s[key]) for s in samples if s[key] is not None] for key in metrics}
    summary = {
        "repeat": len(samples),
        "min": {key: min(rows) for key, rows in values.items() if rows},
        "median": {key: round(median(rows), 1) for key, rows in values.items() if rows},
        "scipy": any(bool(s["scipy"]) for s in samples),
        "webengine": any(bool(s["webengine"]) for s in samples),
        "samples": samples,
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
