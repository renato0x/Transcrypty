"""Main entrypoint wiring NotchWidget, TrayIcon, SettingsPanel, GlobalHotkeyService, and SessionController."""
from __future__ import annotations

import ctypes
import os
import sys
import threading
import traceback
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from core import autostart, config, paths
from core.hotkey import GlobalHotkeyService
from core.logger import setup_logger
from core.session import SessionController
from core.updater import UpdateChecker, UpdateInfo, launch_installer
from version import VERSION
from widgets.notch import NotchWidget
from widgets.settings_panel import SettingsPanel
from widgets.tray import TrayIcon

ERROR_ALREADY_EXISTS = 183
_logger = None


def _resource_path(rel_path: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel_path)


def _ensure_logo() -> Optional[str]:
    preferred = ("logo.ico", "logo.png") if sys.platform == "win32" else ("logo.png", "logo.ico")
    for name in preferred:
        path = _resource_path(name)
        if os.path.exists(path):
            return path
    try:
        import logo_source

        logo_source.main()
    except Exception:
        pass
    for name in preferred:
        path = _resource_path(name)
        if os.path.exists(path):
            return path
    return None


class SingleInstanceLock:
    """Cross-platform single-instance lock using a Win32 mutex or POSIX flock."""

    def __init__(self) -> None:
        self._mutex = None
        self._fd: Optional[int] = None

    def acquire(self) -> bool:
        if sys.platform == "win32":
            mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\Transcrypty")
            if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
                ctypes.windll.kernel32.CloseHandle(mutex)
                return False
            self._mutex = mutex
            return True
        import fcntl

        lock_path = paths.lock_file_path()
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._fd = fd
            return True
        except OSError:
            return False

    def release(self) -> None:
        if self._mutex is not None:
            try:
                ctypes.windll.kernel32.CloseHandle(self._mutex)
            except Exception:
                pass
            self._mutex = None
        if self._fd is not None:
            try:
                import fcntl

                fcntl.flock(self._fd, fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                os.close(self._fd)
            except Exception:
                pass
            self._fd = None


def _handle_exception(exc_type, exc_value, exc_tb) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_tb)
        return
    if _logger is not None:
        _logger.critical("Erro nao tratado", exc_info=(exc_type, exc_value, exc_tb))
    tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    msg = QMessageBox()
    msg.setIcon(QMessageBox.Icon.Critical)
    msg.setWindowTitle("Transcrypty")
    msg.setText("Ocorreu um erro inesperado.")
    log_path = os.path.join(paths.logs_dir(), "app.log")
    msg.setInformativeText(f"Detalhes salvos em:\n{log_path}")
    msg.setDetailedText(tb_text)
    msg.exec()


class AppController(QObject):
    """Coordinates UI, hotkey service, ASR session, and background update checks."""

    def __init__(
        self,
        app: QApplication,
        cfg: Optional[dict] = None,
        icon_path: Optional[str] = None,
        notch: Optional[NotchWidget] = None,
        panel: Optional[SettingsPanel] = None,
        tray: Optional[TrayIcon] = None,
        hotkey_service: Optional[GlobalHotkeyService] = None,
        session: Optional[SessionController] = None,
        checker: Optional[UpdateChecker] = None,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self.app = app
        self.cfg = dict(cfg) if cfg is not None else config.load()

        self.notch = notch or NotchWidget(self.cfg)
        self.panel = panel or SettingsPanel(self.cfg, autostart_getter=autostart.is_enabled)
        self.tray = tray or TrayIcon(icon_path=icon_path)
        self.hotkey_service = hotkey_service or GlobalHotkeyService(
            hotkey=str(self.cfg.get("hotkey", "ctrl+shift")),
            mode=str(self.cfg.get("mode", "toggle")),
        )
        self.session = session or SessionController(self.cfg)
        self.checker = checker or UpdateChecker()

        self._manual_update_check = False
        self._update_busy = False
        self._downloading_update = False
        self._pending_update_info: Optional[UpdateInfo] = None

        self._wire_signals()

    def _wire_signals(self) -> None:
        # GlobalHotkeyService -> SessionController
        self.hotkey_service.tap_triggered.connect(self._on_hotkey_tap)
        self.hotkey_service.push_started.connect(self.session.on_push_start)
        self.hotkey_service.push_stopped.connect(self.session.on_push_stop)
        self.hotkey_service.hook_error.connect(self.notch.show_error)

        # SessionController -> NotchWidget & Config sync
        self.session.state_changed.connect(self._on_session_state_changed)
        self.session.level_changed.connect(self.notch.set_level)
        self.session.partial_text_changed.connect(self.notch.set_partial_text)
        self.session.download_progress.connect(self.notch.set_download_progress)
        self.session.notification_requested.connect(self.notch.show_notification)
        self.session.error_occurred.connect(self.notch.show_error)
        if hasattr(self.session, "config_updated"):
            self.session.config_updated.connect(self._on_session_config_updated)

        # NotchWidget -> Config & SettingsPanel
        self.notch.position_changed.connect(self._on_notch_position_changed)

        # SettingsPanel -> Session, Notch, Hotkey, App
        self.panel.settings_changed.connect(self._on_settings_changed)
        self.panel.hotkey_capture_changed.connect(self.hotkey_service.suspend)
        self.panel.check_updates_requested.connect(lambda: self.start_update_check(manual=True))
        self.panel.about_requested.connect(self.panel.show_about_dialog)
        self.panel.quit_requested.connect(self.app.quit)

        # TrayIcon -> Panel, Updater, Quit
        self.tray.toggle_panel_requested.connect(self._toggle_panel)
        self.tray.check_updates_requested.connect(lambda: self.start_update_check(manual=True))
        self.tray.about_requested.connect(self.panel.show_about_dialog)
        self.tray.quit_requested.connect(self.app.quit)

        # UpdateChecker (thread-safe QueuedConnection)
        self.checker.update_available.connect(
            self._on_update_available, Qt.ConnectionType.QueuedConnection
        )
        self.checker.up_to_date.connect(
            self._on_up_to_date, Qt.ConnectionType.QueuedConnection
        )
        self.checker.download_progress.connect(
            self._on_update_download_progress, Qt.ConnectionType.QueuedConnection
        )
        self.checker.ready_to_install.connect(
            self._on_update_ready, Qt.ConnectionType.QueuedConnection
        )
        self.checker.error.connect(
            self._on_update_error, Qt.ConnectionType.QueuedConnection
        )

    def start(self, check_updates: bool = True) -> None:
        self.notch.show()
        self.tray.show()
        self.hotkey_service.start()
        if check_updates:
            self.start_update_check(manual=False)

    def shutdown(self) -> None:
        self.hotkey_service.stop()
        self.session.cleanup()
        self.tray.hide()
        self.panel.hide()
        self.notch.close()

    def _on_hotkey_tap(self) -> None:
        if self.cfg.get("mode", "toggle") in ("toggle", "auto"):
            self.session.on_tap()

    def _on_notch_position_changed(self, pos: object) -> None:
        self.cfg["notch_pos"] = pos
        config.save(self.cfg)
        self.panel.set_config(self.cfg)

    def _on_session_state_changed(self, state: str) -> None:
        self.notch.set_state(state)

        if state == "idle" and self._pending_update_info is not None:
            self._flush_pending_update()

    def _on_session_config_updated(self, new_cfg: dict) -> None:
        old_hotkey = self.cfg.get("hotkey")
        old_mode = self.cfg.get("mode")
        self.cfg = dict(new_cfg)
        self.panel.set_config(self.cfg)
        self.notch.apply_config(self.cfg)
        if self.cfg.get("hotkey") != old_hotkey or self.cfg.get("mode") != old_mode:
            self.hotkey_service.update_hotkey(
                str(self.cfg.get("hotkey", "ctrl+shift")),
                str(self.cfg.get("mode", "toggle")),
            )

    def _on_settings_changed(self, new_cfg: dict) -> None:
        old_hotkey = self.cfg.get("hotkey")
        old_mode = self.cfg.get("mode")
        self.cfg = dict(new_cfg)
        self.session.apply_config(self.cfg)
        self.notch.apply_config(self.cfg)
        if self.cfg.get("hotkey") != old_hotkey or self.cfg.get("mode") != old_mode:
            self.hotkey_service.update_hotkey(
                str(self.cfg.get("hotkey", "ctrl+shift")),
                str(self.cfg.get("mode", "toggle")),
            )

    def _toggle_panel(self) -> None:
        if self.panel.isVisible():
            self.panel.hide()
        else:
            self.panel.show_near_tray(self.tray.geometry())

    def start_update_check(self, manual: bool = False) -> None:
        if self._update_busy or self._downloading_update:
            return
        self._manual_update_check = bool(manual)
        self._update_busy = True
        threading.Thread(target=self.checker.run, daemon=True).start()

    def _on_update_available(self, info: UpdateInfo, manual: Optional[bool] = None) -> None:
        self._update_busy = False
        is_manual = self._manual_update_check if manual is None else bool(manual)
        if not is_manual:
            if self.notch.state in ("listening", "live", "processing", "download") or (
                getattr(self.session, "state", "idle")
                in ("listening", "live", "processing", "downloading")
            ):
                self._pending_update_info = info
                return
            if self.notch.state in ("notification", "error"):
                self._pending_update_info = info
                QTimer.singleShot(300, self._flush_pending_update)
                return
            self.notch.show_notification(
                "Atualização disponível",
                f"Versão v{info.version} pronta",
                duration_ms=3500,
            )
            return

        reply = QMessageBox.question(
            None,
            "Atualização disponível",
            f"A versão v{info.version} está disponível.\nDeseja baixar e instalar agora?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._downloading_update = True
            self.notch.set_state(
                "download",
                progress=0.0,
                label=f"Atualizando v{info.version}",
            )
            threading.Thread(
                target=lambda: self.checker.download(info),
                daemon=True,
            ).start()

    def _flush_pending_update(self) -> None:
        if self._pending_update_info is None:
            return
        if self.notch.state in ("listening", "live", "processing", "download") or (
            getattr(self.session, "state", "idle")
            in ("listening", "live", "processing", "downloading")
        ):
            return
        if self.notch.state in ("notification", "error"):
            QTimer.singleShot(300, self._flush_pending_update)
            return
        info = self._pending_update_info
        self._pending_update_info = None
        self.notch.show_notification(
            "Atualização disponível",
            f"Versão v{info.version} pronta",
            duration_ms=3500,
        )

    def _on_up_to_date(self) -> None:
        self._update_busy = False
        if self._manual_update_check:
            self.notch.show_notification(
                "Transcrypty",
                f"Você já está na v{VERSION}",
                icon="check",
            )

    def _on_update_download_progress(self, progress: float) -> None:
        self.notch.set_download_progress(progress)

    def _on_update_ready(self, installer_path: str) -> None:
        self._downloading_update = False
        try:
            launch_installer(installer_path)
            self.app.quit()
        except Exception as exc:
            if _logger is not None:
                _logger.warning("Falha ao iniciar instalador: %s", exc)
            self.notch.show_error("Falha ao iniciar atualização")

    def _on_update_error(self, message: str) -> None:
        self._update_busy = False
        self._downloading_update = False
        if _logger is not None:
            _logger.warning("Erro na atualização: %s", message)
        if self._manual_update_check:
            self.notch.show_error("Erro ao verificar atualização")


def main() -> int:
    global _logger
    _logger = setup_logger()
    _logger.info("Transcrypty %s started", VERSION)

    lock = SingleInstanceLock()
    if not lock.acquire():
        return 0

    sys.excepthook = _handle_exception

    app = QApplication(sys.argv)
    app.setApplicationName("Transcrypty")
    app.setApplicationVersion(VERSION)
    app.setOrganizationName("renato0x")
    app.setQuitOnLastWindowClosed(False)

    ico_path = _ensure_logo()
    if ico_path:
        app.setWindowIcon(QIcon(ico_path))

    qss_path = _resource_path("style.qss")
    if os.path.exists(qss_path):
        with open(qss_path, encoding="utf-8") as f:
            app.setStyleSheet(f.read())

    controller = AppController(app=app, icon_path=ico_path)
    app.aboutToQuit.connect(controller.shutdown)
    controller.start(check_updates=True)

    try:
        exit_code = app.exec()
    finally:
        lock.release()
    return int(exit_code)


if __name__ == "__main__":
    sys.exit(main())
