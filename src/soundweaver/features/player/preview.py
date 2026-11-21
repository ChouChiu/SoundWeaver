"""Background preview render job for the player video panel."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from soundweaver.core.cancel import CancellationToken, ProcessingCancelled
from soundweaver.core.i18n import t
from soundweaver.core.task import Progress


class PreviewJob(QThread):
    """Renders a few seconds of the player video off the UI thread."""

    progress = Signal(int, str)
    # the preview file, or None with the error (empty when cancelled)
    done = Signal(object, str)

    def __init__(self, render, target: Path, parent=None) -> None:
        super().__init__(parent)
        self._render = render
        self.target = target
        self.token = CancellationToken()

    def run(self) -> None:
        progress = Progress(self.progress.emit, t("step.frame_render"))
        try:
            self._render(self.target, self.token, progress.fraction, progress.status)
        except ProcessingCancelled:
            self.done.emit(None, "")
            return
        except Exception as error:
            self.done.emit(None, str(error) or type(error).__name__)
            return
        self.done.emit(self.target, "")
