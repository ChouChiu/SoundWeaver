from __future__ import annotations

import multiprocessing
import sys
from importlib.resources import files
from pathlib import Path

# Required for PyInstaller frozen executables on Windows:
# Intercept worker processes spawned by multiprocessing before initializing Qt GUI.
multiprocessing.freeze_support()
if getattr(sys, "frozen", False):
    multiprocessing.set_executable(sys.executable)


def main() -> int:
    multiprocessing.freeze_support()
    from soundweaver.core.logs import setup_logging

    setup_logging()
    from PySide6.QtCore import QLibraryInfo, QLocale, QSettings, Qt, QTranslator
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)

    from soundweaver.core.i18n import (
        LANG_EN,
        LANG_ZH_CN,
        LANG_ZH_TW,
        set_language,
        t,
    )
    from soundweaver.core.paths import sweep_scratch
    from soundweaver.ui.main_window import MainWindow

    sweep_scratch()

    app = QApplication(sys.argv)
    app.setOrganizationName("SoundWeaver")
    app.setApplicationName("SoundWeaver")

    # Warm the font catalogue while the rest of startup runs: the first font list
    # otherwise runs `fc-list` on the GUI thread and delays first paint. QFontDatabase
    # needs the application object, so this waits for it; Qt 6 reads are thread-safe.
    from soundweaver.ui.fonts import warm_async

    warm_async()

    # Initialize localization
    settings = QSettings()
    lang = settings.value("language", None)
    if not lang:
        loc = QLocale.system().name().lower()
        if "tw" in loc or "hk" in loc or "mo" in loc:
            lang = LANG_ZH_TW
        elif "zh" in loc:
            lang = LANG_ZH_CN
        else:
            lang = LANG_EN
    set_language(lang)

    app.setApplicationDisplayName(t("app.title"))
    app_icon = QIcon(str(files("soundweaver").joinpath("assets", "soundweaver.svg")))
    app.setWindowIcon(app_icon)

    from soundweaver.ui import fluent
    from soundweaver.ui.logs import InterruptHandler, route_qt_messages

    route_qt_messages()
    fluent.apply_theme(app)

    if lang == LANG_ZH_TW:
        QLocale.setDefault(QLocale(QLocale.Language.Chinese, QLocale.Country.Taiwan))
    elif lang == LANG_ZH_CN:
        QLocale.setDefault(QLocale(QLocale.Language.Chinese, QLocale.Country.China))
    else:
        QLocale.setDefault(QLocale(QLocale.Language.English, QLocale.Country.UnitedStates))

    translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    translator = QTranslator(app)
    if translator.load(QLocale(), "qtbase", "_", translations):
        app.installTranslator(translator)

    from soundweaver.core.sources import kind_of

    window = MainWindow()
    window.setWindowIcon(app_icon)
    args = [Path(a).expanduser() for a in sys.argv[1:] if not a.startswith("-")]
    audio = [a for a in args if a.is_file() and kind_of(a) == "audio"]
    if any(a.is_dir() for a in args) or len(audio) > 1:
        # a folder or several tracks: a batch (an album, for a folder)
        window.add_batch(args)
    else:
        if audio:
            window.set_audio(audio[0])
            non_audio = [a for a in args if a != audio[0]]
            if non_audio:
                window.set_cover(non_audio[0])
        elif args and args[0].is_file():
            window.set_audio(args[0])
            if len(args) > 1 and args[1].is_file():
                window.set_cover(args[1])
    window.show()
    interrupt = InterruptHandler(app, window.close_without_asking)  # noqa: F841 - lives with the loop
    return app.exec()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
