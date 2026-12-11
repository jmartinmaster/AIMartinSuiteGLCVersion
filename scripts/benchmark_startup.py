#!/usr/bin/env python3
"""Automated cold and warm startup benchmark for Production Logging Center (v2.6.0 #49 / #87).

Measures:
  1. Cold launcher import latency (fresh Python subprocess)
  2. Cold ModuleRegistry load latency (repeated instantiations)
  3. Warm PyQt6 Host Shell + Dispatcher + Form Loader initialization (offscreen)
  4. Warm theme token + stylesheet generation loop
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_subprocess_timer(python_code: str) -> float:
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    start = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-c", python_code],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    stdout = proc.stdout.strip()
    if stdout:
        try:
            return float(stdout.splitlines()[-1])
        except ValueError:
            pass
    return elapsed_ms


def benchmark_cold_launcher_import(runs: int = 3) -> dict:
    code = (
        "import time; t0 = time.perf_counter(); "
        "import launcher; "
        "print(f'{(time.perf_counter() - t0) * 1000.0:.2f}')"
    )
    samples = [_run_subprocess_timer(code) for _ in range(runs)]
    return {"median_ms": round(statistics.median(samples), 2), "samples_ms": [round(s, 2) for s in samples]}


def benchmark_module_registry_loads(iterations: int = 200) -> dict:
    sys.path.insert(0, str(REPO_ROOT))
    from app.module_registry import ModuleRegistry

    t0 = time.perf_counter()
    for _ in range(iterations):
        reg = ModuleRegistry()
        _ = reg.list_modules()
        _ = reg.get_navigation_module_names()
        _ = reg.get_launcher_module_names()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {"total_ms": round(elapsed_ms, 2), "per_call_ms": round(elapsed_ms / iterations, 4), "iterations": iterations}


def benchmark_warm_shell_and_form_loader() -> dict:
    with tempfile.TemporaryDirectory() as tmp_dir:
        code = f"""
import os, shutil, time
from unittest import mock
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["XDG_DATA_HOME"] = {tmp_dir!r}
os.environ["LOCALAPPDATA"] = {tmp_dir!r}
from app import utils as path_utils
shutil.copytree(os.path.join(path_utils.source_root_path(), "data", "config"), os.path.join({tmp_dir!r}, "production-logging-center-glc", "data", "config"))
path_utils.legacy_external_base_paths = lambda: []
from app.security import Gatekeeper
Gatekeeper._notify_non_secure_general_vault_created = lambda self, *a, **kw: None
t0 = time.perf_counter()
from launcher import create_qt_application
from app.views.pyqt6_host_shell_view import PyQt6HostShellView
from app.controllers.app_controller import Dispatcher
app = create_qt_application()
host_shell = PyQt6HostShellView(theme_name="martin_modern_light", runtime_settings={{"ui_shell_backend": "pyqt6"}})
dispatcher = Dispatcher(
    host_shell,
    runtime_settings_override={{"ui_shell_backend": "pyqt6", "active_ui_shell_backend": "pyqt6"}},
    host_ui_adapter_factory=lambda backend, _d: host_shell.host_ui_adapter if backend == "pyqt6" else None,
    shell_view_factory=lambda root, _u, _d: root,
)
dispatcher.load_module("production_log", use_transition=False)
print(f"{{(time.perf_counter() - t0) * 1000.0:.2f}}")
"""
        elapsed_ms = _run_subprocess_timer(code)
    return {"cold_shell_and_form_loader_ms": round(elapsed_ms, 2)}


def main():
    parser = argparse.ArgumentParser(description="Run startup performance benchmarks.")
    parser.add_argument("--runs", type=int, default=3, help="Number of cold import runs (default: 3).")
    parser.add_argument("--json", action="store_true", help="Output JSON only.")
    args = parser.parse_args()

    results = {
        "cold_launcher_import": benchmark_cold_launcher_import(runs=args.runs),
        "module_registry_200x": benchmark_module_registry_loads(iterations=200),
        "shell_and_form_loader": benchmark_warm_shell_and_form_loader(),
    }
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print("=== Startup Performance Benchmark ===")
        print(f"  Cold launcher import (median {args.runs}x): {results['cold_launcher_import']['median_ms']} ms  {results['cold_launcher_import']['samples_ms']}")
        print(f"  ModuleRegistry x200:                 {results['module_registry_200x']['total_ms']} ms  ({results['module_registry_200x']['per_call_ms']} ms/call)")
        print(f"  Full Shell + Form Loader startup:    {results['shell_and_form_loader']['cold_shell_and_form_loader_ms']} ms")


if __name__ == "__main__":
    main()
