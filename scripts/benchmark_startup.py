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


def benchmark_theme_cache(iterations: int = 500) -> dict:
    sys.path.insert(0, str(REPO_ROOT))
    from app.theme_manager import get_qt_stylesheet, get_theme_tokens

    # Prime cache
    _ = get_theme_tokens("martin_modern_light")
    _ = get_qt_stylesheet("martin_modern_light")

    t0 = time.perf_counter()
    for _ in range(iterations):
        _ = get_theme_tokens("martin_modern_light")
        _ = get_qt_stylesheet("martin_modern_light")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {"total_ms": round(elapsed_ms, 2), "per_call_ms": round(elapsed_ms / iterations, 4), "iterations": iterations}


DEFAULT_REGRESSION_GATES_MS = {
    "cold_launcher_import_ms": 40.0,
    "module_registry_200x_ms": 15.0,
    "theme_cache_500x_ms": 15.0,
    "shell_and_form_loader_ms": 500.0,
}


def main():
    parser = argparse.ArgumentParser(description="Run startup performance benchmarks and optional regression gate (#88).")
    parser.add_argument("--runs", type=int, default=3, help="Number of cold import runs (default: 3).")
    parser.add_argument("--json", action="store_true", help="Output JSON only.")
    parser.add_argument("--gate", action="store_true", help="Exit non-zero if any regression threshold is exceeded.")
    args = parser.parse_args()

    results = {
        "cold_launcher_import": benchmark_cold_launcher_import(runs=args.runs),
        "module_registry_200x": benchmark_module_registry_loads(iterations=200),
        "theme_cache_500x": benchmark_theme_cache(iterations=500),
        "shell_and_form_loader": benchmark_warm_shell_and_form_loader(),
    }
    failures = []
    if results["cold_launcher_import"]["median_ms"] > DEFAULT_REGRESSION_GATES_MS["cold_launcher_import_ms"]:
        failures.append(f"cold_launcher_import {results['cold_launcher_import']['median_ms']} ms > {DEFAULT_REGRESSION_GATES_MS['cold_launcher_import_ms']} ms")
    if results["module_registry_200x"]["total_ms"] > DEFAULT_REGRESSION_GATES_MS["module_registry_200x_ms"]:
        failures.append(f"module_registry_200x {results['module_registry_200x']['total_ms']} ms > {DEFAULT_REGRESSION_GATES_MS['module_registry_200x_ms']} ms")
    if results["theme_cache_500x"]["total_ms"] > DEFAULT_REGRESSION_GATES_MS["theme_cache_500x_ms"]:
        failures.append(f"theme_cache_500x {results['theme_cache_500x']['total_ms']} ms > {DEFAULT_REGRESSION_GATES_MS['theme_cache_500x_ms']} ms")
    if results["shell_and_form_loader"]["cold_shell_and_form_loader_ms"] > DEFAULT_REGRESSION_GATES_MS["shell_and_form_loader_ms"]:
        failures.append(f"shell_and_form_loader {results['shell_and_form_loader']['cold_shell_and_form_loader_ms']} ms > {DEFAULT_REGRESSION_GATES_MS['shell_and_form_loader_ms']} ms")

    results["gate_passed"] = not failures
    results["gate_failures"] = failures

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print("=== Startup Performance Benchmark ===")
        print(f"  Cold launcher import (median {args.runs}x): {results['cold_launcher_import']['median_ms']} ms  {results['cold_launcher_import']['samples_ms']}")
        print(f"  ModuleRegistry x200:                 {results['module_registry_200x']['total_ms']} ms  ({results['module_registry_200x']['per_call_ms']} ms/call)")
        print(f"  Theme tokens + QSS cache x500:       {results['theme_cache_500x']['total_ms']} ms  ({results['theme_cache_500x']['per_call_ms']} ms/call)")
        print(f"  Full Shell + Form Loader startup:    {results['shell_and_form_loader']['cold_shell_and_form_loader_ms']} ms")
        print(f"  Regression Gate:                     {'PASS' if results['gate_passed'] else 'FAIL: ' + '; '.join(failures)}")

    if args.gate and failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
