# Production Logging Center (GLC Edition)
# Copyright (C) 2026 Jamie Martin
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
import argparse
from contextlib import contextmanager
import gc
import json
import os
import signal
import sys

__module_name__ = "Dispatcher Core"
__version__ = "2.6.0"
LAYOUT_MANAGER_QT_SESSION_ENV = "AIMARTIN_LAYOUT_MANAGER_QT_SESSION"


@contextmanager
def _gc_import_guard():
    """Temporarily pause cyclic GC during heavy module import / shell bootstrap (#96)."""
    was_enabled = gc.isenabled()
    if was_enabled:
        gc.disable()
    try:
        yield
    finally:
        if was_enabled:
            gc.enable()


def _import_qt_core():
    try:
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication
        return Qt, QApplication, True
    except ImportError:
        return None, None, False


class _SigintCoordinator:
    def __init__(self, root, dispatcher):
        self.root = root
        self.dispatcher = dispatcher
        self.sigint_count = 0
        self.pending_sigint = False
        self.graceful_shutdown_requested = False
        self._poll_after_id = None

    def handle_signal(self, _signum, _frame):
        self.sigint_count += 1
        self.pending_sigint = True
        if self.sigint_count == 1:
            sys.stderr.write("Ctrl+C received. Requesting graceful shutdown...\n")
            sys.stderr.flush()
            return
        sys.stderr.write("Second Ctrl+C received. Forcing exit.\n")
        sys.stderr.flush()

    def start(self):
        self._schedule_poll()

    def stop(self):
        if self._poll_after_id is None:
            return
        try:
            self.root.after_cancel(self._poll_after_id)
        except Exception:
            pass
        self._poll_after_id = None

    def _schedule_poll(self):
        try:
            self._poll_after_id = self.root.after(100, self._poll)
        except Exception:
            self._poll_after_id = None

    def _poll(self):
        self._poll_after_id = None
        if self.pending_sigint:
            self.pending_sigint = False
            if not self.graceful_shutdown_requested:
                self.graceful_shutdown_requested = True
                try:
                    self.dispatcher.shutdown()
                except Exception as exc:
                    from app.app_logging import log_exception
                    log_exception("launcher.sigint_shutdown", exc)
                    os._exit(130)
            else:
                os._exit(130)
        self._schedule_poll()


def create_qt_application(theme_name=None, theme_tokens=None):
    Qt, QApplication, pyqt6_ok = _import_qt_core()
    if not pyqt6_ok:
        raise RuntimeError("PyQt6 is not installed in the active Python environment.")

    from app.theme_manager import DEFAULT_THEME, get_qt_palette, get_qt_stylesheet, normalize_theme

    application = QApplication.instance()
    if application is None:
        try:
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)
        except AttributeError:
            pass
        try:
            QApplication.setHighDpiScaleFactorRoundingPolicy(
                Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
            )
        except AttributeError:
            pass
        application = QApplication([sys.argv[0]])

    target_theme = normalize_theme(theme_name or DEFAULT_THEME) if theme_tokens is None else None
    if target_theme is None or getattr(application, "_martin_applied_theme_name", None) != target_theme:
        application.setStyleSheet(get_qt_stylesheet(theme_name=theme_name, theme_tokens=theme_tokens))
        application.setPalette(get_qt_palette(theme_name=theme_name, theme_tokens=theme_tokens))
        application._martin_applied_theme_name = target_theme
    return application


def run_application(main_module=None, initial_module_name=None):
    with _gc_import_guard():
        from app.app_logging import log_exception
        from app.app_platform import (
            SPLASH_LOGO_RELATIVE_PATH,
            apply_app_icon,
            apply_windows_app_id,
            retarget_pinned_taskbar_shortcuts,
        )
        from app.controllers.app_controller import Dispatcher
        from app.external_data_registry import ExternalDataRegistry
        from app.theme_manager import DEFAULT_THEME, normalize_theme
        from app.utils import resource_path

    _, _, pyqt6_ok = _import_qt_core()
    if os.environ.get("AIMARTIN_START_LIBRARIAN") == "1":
        import threading
        from pathlib import Path
        from project_librarian import run_librarian_mcp_server
        def _bg_mcp():
            try:
                run_librarian_mcp_server(
                    repo_root=Path(__file__).resolve().parent,
                    transport="streamable-http",
                    host="127.0.0.1",
                    port=8765,
                    refresh_first=False,
                    refresh_interval_seconds=0
                )
            except Exception as e:
                import sys
                print(f"Error starting background librarian server: {e}", file=sys.stderr)
        
        t = threading.Thread(target=_bg_mcp, name="bg-librarian-mcp", daemon=True)
        t.start()
        print("Project Librarian background MCP server thread started on http://127.0.0.1:8765/ (profiling main app process)")

    data_registry = ExternalDataRegistry()
    settings_path = data_registry.resolve_read_path("settings")
    theme_name = DEFAULT_THEME
    ui_shell_backend = "pyqt6"
    runtime_settings = {"ui_shell_backend": ui_shell_backend}
    if main_module is None:
        import sys

        main_module = sys.modules.get("main") or sys.modules.get("__main__") or sys.modules.get(__name__)

    if os.path.exists(settings_path):
        try:
            with open(settings_path, "r", encoding="utf-8") as handle:
                settings_payload = json.load(handle)
                if isinstance(settings_payload, dict):
                    runtime_settings = dict(settings_payload)
                    theme_name = normalize_theme(settings_payload.get("theme", DEFAULT_THEME))
                    ui_shell_backend = str(settings_payload.get("ui_shell_backend", "pyqt6") or "pyqt6").strip().lower()
        except Exception as exc:
            log_exception("main.__main__.load_theme", exc)

    if ui_shell_backend == "tk":
        raise RuntimeError(
            "The Tk host was removed in Phase 9. Configure ui_shell_backend='pyqt6' and use the PyQt6 runtime."
        )

    if ui_shell_backend not in {"pyqt6"}:
        ui_shell_backend = "pyqt6"

    if not pyqt6_ok:
        raise RuntimeError(
            "PyQt6 is not installed in the active Python environment. The Tk fallback was removed in Phase 9."
        )

    active_shell_backend = "pyqt6"
    shell_backend_fallback_reason = None

    runtime_settings["ui_shell_backend"] = ui_shell_backend
    runtime_settings["active_ui_shell_backend"] = active_shell_backend
    runtime_settings["ui_shell_backend_fallback_reason"] = shell_backend_fallback_reason
    runtime_settings["phase9_tk_removed"] = True

    from app.views.pyqt6_host_shell_view import PyQt6HostShellView

    apply_windows_app_id()
    if getattr(sys, "frozen", False) and sys.platform.startswith("win"):
        try:
            retarget_pinned_taskbar_shortcuts(sys.executable, __version__)
        except Exception as exc:
            log_exception("launcher.retarget_taskbar_shortcuts", exc)
    application = create_qt_application(theme_name=theme_name)
    apply_app_icon(application)
    startup_splash = None
    try:
        from app.splash import show_splash_screen

        startup_splash = show_splash_screen(
            duration=5000,
            logo_path=resource_path(SPLASH_LOGO_RELATIVE_PATH),
            theme_name=theme_name,
        )
    except Exception as exc:
        log_exception("launcher.startup_splash", exc)

    host_shell = PyQt6HostShellView(
        theme_name=theme_name,
        runtime_settings=runtime_settings,
        initial_module_name=initial_module_name,
    )
    apply_app_icon(host_shell)
    if startup_splash is not None:
        try:
            startup_splash.attach_host_shell(host_shell)
        except Exception as exc:
            log_exception("launcher.startup_splash.attach", exc)

    dispatcher = Dispatcher(
        host_shell,
        main_module=main_module,
        initial_module_name=initial_module_name,
        runtime_settings_override=runtime_settings,
        host_ui_adapter_factory=lambda backend, _dispatcher: host_shell.host_ui_adapter if backend == "pyqt6" else None,
        shell_view_factory=lambda root, _update_coordinator, _dispatcher: root,
    )

    previous_sigint_handler = None
    sigint_coordinator = None
    try:
        previous_sigint_handler = signal.getsignal(signal.SIGINT)
        sigint_coordinator = _SigintCoordinator(host_shell, dispatcher)
        signal.signal(signal.SIGINT, sigint_coordinator.handle_signal)
        sigint_coordinator.start()
    except (AttributeError, ValueError) as exc:
        log_exception("launcher.sigint_setup.pyqt6", exc)
        previous_sigint_handler = None
        sigint_coordinator = None

    try:
        host_shell.show()
        application.processEvents()
        if startup_splash is not None and not bool(getattr(startup_splash, "host_shell_ready", False)):
            startup_splash.mark_host_shell_ready()
        return application.exec()
    finally:
        if startup_splash is not None:
            try:
                startup_splash.close()
            except Exception:
                pass
        if sigint_coordinator is not None:
            sigint_coordinator.stop()
        if previous_sigint_handler is not None:
            try:
                signal.signal(signal.SIGINT, previous_sigint_handler)
            except (AttributeError, ValueError):
                pass


def run_special_mode_from_environment():
    session_path = os.environ.get(LAYOUT_MANAGER_QT_SESSION_ENV, "").strip()
    if not session_path:
        return None

    try:
        from app.sidecar import run_generic_qt_session
    except ImportError:
        import sys
        print("Standalone session support (sidecar) is not bundled in this build.", file=sys.stderr)
        return 2

    return run_generic_qt_session(session_path)


def build_argument_parser():
    from app.module_registry import get_launcher_module_names

    launcher_module_names = get_launcher_module_names()
    parser = argparse.ArgumentParser(
        description="Launch Production Logging Center or open the shell focused on a specific module.",
    )
    parser.add_argument(
        "--module",
        choices=launcher_module_names,
        help="Open the application shell focused on the specified module.",
    )
    return parser


def main(argv=None):
    if os.environ.get("AIMARTIN_CHILD_PROCESS") != "1":
        from app.crash_handler import run_monitor_loop

        run_monitor_loop()
        return 0
    else:
        from app.crash_handler import install_child_crash_handler

        install_child_crash_handler()

    special_mode_exit_code = run_special_mode_from_environment()
    if special_mode_exit_code is not None:
        return special_mode_exit_code
    args = build_argument_parser().parse_args(argv)
    run_application(initial_module_name=args.module)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
