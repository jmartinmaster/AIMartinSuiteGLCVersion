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

import importlib
import importlib.util
import hashlib
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import argparse
import time
from pathlib import Path, PurePosixPath, PureWindowsPath

from app.app_identity import DEB_PACKAGE_NAME, LEGACY_DEB_NAME, LEGACY_EXE_NAME, format_versioned_deb_name, format_versioned_exe_name, load_version_from_main, normalize_version, parse_version, parse_versioned_deb_name, parse_versioned_exe_name
from app.external_data_registry import ExternalDataRegistry
from app.update_integrity import compute_manifest_file_sha256, is_module_manifest_artifact, verify_manifest_artifacts_against_source
from symbol_index import DEFAULT_OUTPUT_DIR as SYMBOL_INDEX_OUTPUT_DIR, SymbolIndexError, generate_symbol_index
from ubuntu_deb_packager import InstalledFile, build_default_package_config, build_ubuntu_deb_package, resolve_debian_architecture

REPO_ROOT = Path(__file__).resolve().parent
VERSION_SOURCE_PATH = REPO_ROOT / "launcher.py"
APP_VERSION = load_version_from_main(str(VERSION_SOURCE_PATH))
EXE_NAME = format_versioned_exe_name(APP_VERSION)
EXE_STEM = os.path.splitext(EXE_NAME)[0]
PRESERVE_DIST = os.environ.get("MARTIN_KEEP_DIST", "1") != "0"
SKIP_TASKKILL = os.environ.get("MARTIN_SKIP_TASKKILL", "0") == "1"
MARTIN_BUILD_TARGET_ENV = "MARTIN_BUILD_TARGET"
MARTIN_WSL_DISTRO_ENV = "MARTIN_WSL_DISTRO"
MARTIN_BUILD_PYTHON_ENV = "MARTIN_BUILD_PYTHON"
MARTIN_MANIFEST_SIGNING_KEY_ENV = "MARTIN_MANIFEST_SIGNING_KEY"
README_BUILD_SECTION = "README.md -> Ubuntu self-build"
MAX_OLD_EXE_ARCHIVE = 10
REQUIRED_BUILD_MODULES = [
    "PIL",
    "PyQt6",
    "PyInstaller",
    "openpyxl",
]
WSL_BUILD_PIP_PACKAGES = [
    "Pillow",
    "PyQt6",
    "PyInstaller",
    "openpyxl",
]
WSL_BUILD_VENV_ROOT = ".venv-linux"
SENSITIVE_RUNTIME_PATHS = [
    ".vault",
    os.path.join("data", "security"),
    os.path.join("data", "backups", "security"),
]
ICON_SOURCE_CANDIDATE_PATHS = [
    REPO_ROOT / "assets" / "icons" / "icon.png",
    REPO_ROOT / "assets" / "icons" / "icon.jpg",
]
ICON_RUNTIME_PNG_SIZES = [16, 24, 32, 48, 64, 512]
ICON_ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
BUILD_DATA_PATHS = [
    ("app", "app"),
    ("assets", "assets"),
    ("docs", "docs"),
    ("templates", "templates"),
    (os.path.join("data", "config", "layout_config.json"), os.path.join("data", "config")),
    (os.path.join("data", "config", "production_log_calculations.json"), os.path.join("data", "config")),
]
HIDDENIMPORTS = [
    "PyQt6",
    "PyQt6.QtCore",
    "PyQt6.QtGui",
    "PyQt6.QtWidgets",
    "openpyxl",
    "openpyxl.cell.cell",
]
COLLECT_SUBMODULE_PACKAGES = [
    "app",
    "openpyxl",
]
EXCLUDED_MODULES = [
    "app.sidecar",
    "tkinter",
    "_tkinter",
    "ttkbootstrap",
    "PIL.ImageTk",
    "PIL._tkinter_finder",
    "PyInstaller",
    # Exclude unused PyQt6 submodules to keep build size under 100MB
    "PyQt6.QtWebEngine",
    "PyQt6.QtWebEngineWidgets",
    "PyQt6.QtWebEngineCore",
    "PyQt6.QtMultimedia",
    "PyQt6.QtQuick",
    "PyQt6.QtQml",
    "PyQt6.QtSql",
    "PyQt6.QtSvg",
    "PyQt6.QtSvgWidgets",
    "PyQt6.QtTest",
    "PyQt6.QtTextToSpeech",
    "PyQt6.QtWebChannel",
    "PyQt6.QtWebSockets",
    "PyQt6.QtXml",
    "PyQt6.QtNetwork",
    "PyQt6.QtQmlModels",
    "PyQt6.QtQuickWidgets",
    "PyQt6.QtDBus",
    # Exclude dev/test/MCP-only dependencies not required by the desktop runtime
    "project_librarian",
    "mcp",
    "pydantic",
    "pydantic_core",
    "anyio",
    "yaml",
    "pytest",
    "_pytest",
    "pluggy",
    "PyQt6.QtDesigner",
    "PyQt6.QtHelp",
    "PyQt6.QtOpenGL",
    "PyQt6.QtOpenGLWidgets",
    "PyQt6.QtPdf",
    "PyQt6.QtPdfWidgets",
    "PyQt6.QtSensors",
    "PyQt6.QtSerialPort",
    "PyQt6.QtPositioning",
    "PyQt6.QtBluetooth",
    "PyQt6.QtNfc",
    "PyQt6.QtRemoteObjects",
    "PyQt6.QtSpatialAudio",
    "PyQt6.QtCharts",
    "PyQt6.QtDataVisualization",
    "PyQt6.lupdate",
    "PyQt6.uic",
]
WINDOWS_TARGET = "windows"
UBUNTU_TARGET = "ubuntu"
ALL_TARGET = "all"
WINDOWS_BUILD_ROOT = REPO_ROOT / "build" / WINDOWS_TARGET
UBUNTU_BUILD_ROOT = REPO_ROOT / "build" / UBUNTU_TARGET
WINDOWS_DIST_ROOT = REPO_ROOT / "dist"
UBUNTU_DIST_ROOT = WINDOWS_DIST_ROOT / UBUNTU_TARGET
UBUNTU_APP_DIST_ROOT = UBUNTU_DIST_ROOT / "app"
UBUNTU_PACKAGE_ROOT = UBUNTU_DIST_ROOT / "package-root"
SANITIZED_RATES_SOURCE = REPO_ROOT / "rates_dummy.json"
PUBLIC_VARIANT_DIST_ROOT = WINDOWS_DIST_ROOT / "variants" / "public"
BUILD_MANAGED_DATA_KEYS = (
    "layout_config",
    "production_log_calculations",
    "form_definitions",
    "settings",
    "rates",
)
PRIVATE_WINDOWS_RUNTIME_SEED_FILES = [
    (REPO_ROOT / "data" / "config" / "layout_config.json", Path("data") / "config" / "layout_config.json"),
    (REPO_ROOT / "data" / "config" / "production_log_calculations.json", Path("data") / "config" / "production_log_calculations.json"),
    (REPO_ROOT / "data" / "config" / "form_definitions.json", Path("data") / "config" / "form_definitions.json"),
    (REPO_ROOT / "data" / "config" / "settings.json", Path("data") / "config" / "settings.json"),
    (REPO_ROOT / "data" / "config" / "rates.json", Path("data") / "config" / "rates.json"),
]
PUBLIC_WINDOWS_RUNTIME_SHARED_SEED_FILES = [
    (REPO_ROOT / "data" / "config" / "layout_config.json", Path("data") / "config" / "layout_config.json"),
    (REPO_ROOT / "data" / "config" / "production_log_calculations.json", Path("data") / "config" / "production_log_calculations.json"),
]
WINDOWS_RUNTIME_LEGACY_FILES = [
    "layout_config.json",
    "production_log_calculations.json",
    "form_definitions.json",
    "settings.json",
    "rates.json",
]
MANIFEST_FILE_PATHS = (
    REPO_ROOT / "manifest.json",
    REPO_ROOT / "manifest_dev.json",
)
MAX_OLD_DEB_ARCHIVE = 10
CHECKSUM_SUFFIX = ".sha256"


class BuildError(RuntimeError):
    pass


_EXTERNAL_DATA_REGISTRY = None


def ensure_repo_root():
    os.chdir(REPO_ROOT)


def _get_external_data_registry():
    global _EXTERNAL_DATA_REGISTRY
    if _EXTERNAL_DATA_REGISTRY is None:
        _EXTERNAL_DATA_REGISTRY = ExternalDataRegistry()
    return _EXTERNAL_DATA_REGISTRY


def sync_managed_runtime_seed_files_for_build():
    data_registry = _get_external_data_registry()
    synced_paths = []
    missing_keys = []

    # NOTE: build-time manifest hashing, Windows runtime seeding, and the
    # runtime registry all need to stay aligned on these managed data files.
    for key in BUILD_MANAGED_DATA_KEYS:
        spec = data_registry.get_spec(key)
        source_path = Path(data_registry.resolve_read_path(key))
        target_path = REPO_ROOT / Path(spec.external_relative_path)

        if source_path.exists() and source_path.is_file():
            target_path.parent.mkdir(parents=True, exist_ok=True)
            if source_path.resolve() != target_path.resolve():
                shutil.copy2(source_path, target_path)
            synced_paths.append(target_path)
            continue

        if key in {"settings", "form_definitions"}:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            default_payload = {}
            with open(target_path, "w", encoding="utf-8") as handle:
                json.dump(default_payload, handle, indent=2)
                handle.write("\n")
            synced_paths.append(target_path)
            continue

        missing_keys.append((key, source_path, target_path))

    if missing_keys:
        missing_details = "; ".join(
            f"{key}: source '{source_path}' -> target '{target_path}'"
            for key, source_path, target_path in missing_keys
        )
        raise BuildError(
            "Managed runtime build inputs are missing. "
            "Open the application once to generate the app-data config files or restore the files before building. "
            f"Missing inputs: {missing_details}"
        )

    if synced_paths:
        print(
            "--- Synced managed runtime build inputs into repo staging: "
            + ", ".join(str(path.relative_to(REPO_ROOT)).replace("\\", "/") for path in synced_paths)
            + " ---"
        )
    return synced_paths


def detect_host_platform():
    if os.name == "nt":
        return WINDOWS_TARGET
    if sys.platform.startswith("linux"):
        return UBUNTU_TARGET
    if sys.platform == "darwin":
        return "macos"
    return sys.platform or os.name


def default_target_for_host(host_platform):
    if host_platform == WINDOWS_TARGET:
        return WINDOWS_TARGET
    if host_platform == UBUNTU_TARGET:
        return UBUNTU_TARGET
    return None


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build Production Logging Center for Windows (.exe) or Ubuntu (.deb).",
    )
    parser.add_argument(
        "--index-only",
        action="store_true",
        help="Refresh the local Python symbol index without building an artifact.",
    )
    parser.add_argument(
        "--librarian-only",
        action="store_true",
        help="Refresh the local project librarian snapshot without building an artifact.",
    )
    parser.add_argument(
        "--module-keys",
        action="store_true",
        help="Refresh only module payload checksum keys in manifest files, then exit.",
    )
    parser.add_argument(
        "--target",
        choices=(WINDOWS_TARGET, UBUNTU_TARGET, ALL_TARGET),
        help="Artifact target to build. Defaults to a prompt in interactive shells and the host-native target otherwise.",
    )
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="Skip the target prompt and default to the host-native target when --target is omitted.",
    )
    parser.add_argument(
        "--wsl-distro",
        help="Optional WSL distro name to use for Ubuntu builds launched from Windows.",
    )
    return parser.parse_args()


def prompt_for_target(host_platform):
    if host_platform == WINDOWS_TARGET:
        options = [
            (WINDOWS_TARGET, "Windows (.exe)"),
            (UBUNTU_TARGET, "Ubuntu (.deb via WSL)"),
            (ALL_TARGET, "All supported targets (.exe + .deb via WSL)"),
        ]
    elif host_platform == UBUNTU_TARGET:
        print("Linux host detected. Defaulting to the Ubuntu (.deb) target.")
        return UBUNTU_TARGET
    else:
        raise BuildError(f"Interactive target selection is not supported on host platform: {host_platform}")

    print("Select a build target:")
    for index, (_target, label) in enumerate(options, start=1):
        print(f"  {index}. {label}")

    while True:
        raw_choice = input("Enter choice [1]: ").strip().lower()
        if raw_choice in {"", "1", WINDOWS_TARGET, "windows", "exe"}:
            return WINDOWS_TARGET
        if raw_choice in {"2", UBUNTU_TARGET, "linux", "deb"}:
            return UBUNTU_TARGET
        if raw_choice in {"3", ALL_TARGET, "both"}:
            return ALL_TARGET
        if raw_choice in {"q", "quit", "exit"}:
            raise BuildError("Build cancelled.")
        print("Invalid selection. Choose 1 for Windows, 2 for Ubuntu, 3 for all supported targets, or q to cancel.")


def resolve_target(args, host_platform):
    env_target = os.environ.get(MARTIN_BUILD_TARGET_ENV, "").strip().lower() or None
    requested_target = args.target or env_target

    if requested_target:
        return requested_target

    if args.non_interactive or not sys.stdin.isatty():
        default_target = default_target_for_host(host_platform)
        if not default_target:
            raise BuildError(
                f"No --target was provided and build.py does not have a default target for host platform {host_platform}."
            )
        print(f"No build target was specified. Defaulting to {default_target} for this {host_platform} host.")
        return default_target

    return prompt_for_target(host_platform)


def resolve_wsl_distro(args):
    return args.wsl_distro or os.environ.get(MARTIN_WSL_DISTRO_ENV, "").strip() or None


def refresh_symbol_index():
    try:
        result = generate_symbol_index(repo_root=REPO_ROOT, output_dir=REPO_ROOT / SYMBOL_INDEX_OUTPUT_DIR)
    except SymbolIndexError as exc:
        raise BuildError(f"Symbol index generation failed: {exc}") from exc

    summary = result["summary"]
    print(
        "Refreshed symbol index: "
        f"{summary['files']} files, "
        f"{summary['classes']} classes, "
        f"{summary['methods']} methods, "
        f"{summary['functions']} functions."
    )
    print(f"- JSON: {result['json_path']}")
    print(f"- Markdown: {result['markdown_path']}")


def refresh_project_librarian():
    from project_librarian import DEFAULT_OUTPUT_DIR as LIBRARIAN_OUTPUT_DIR, ProjectLibrarianError, refresh_librarian_snapshot

    try:
        result = refresh_librarian_snapshot(repo_root=REPO_ROOT, output_dir=REPO_ROOT / LIBRARIAN_OUTPUT_DIR)
    except ProjectLibrarianError as exc:
        raise BuildError(f"Project librarian refresh failed: {exc}") from exc

    summary = result["snapshot"]["summary"]
    print(
        "Refreshed project librarian: "
        f"{summary['files']} files, "
        f"{summary['symbols']} symbols, "
        f"{summary['changed_files']} changed files."
    )
    print(f"- Snapshot: {result['snapshot_path']}")
    print(f"- History: {result['history_path']}")
    print(f"- Corpus: {result['corpus_path']}")


def validate_target_for_host(target, host_platform):
    if target == ALL_TARGET:
        if host_platform != WINDOWS_TARGET:
            raise BuildError("The combined 'all' target is currently supported only on Windows hosts, where Ubuntu builds run through WSL.")
        return
    if target == WINDOWS_TARGET and host_platform != WINDOWS_TARGET:
        raise BuildError("Windows .exe builds are only supported when build.py is running on Windows.")
    if target == UBUNTU_TARGET and host_platform not in {WINDOWS_TARGET, UBUNTU_TARGET}:
        raise BuildError("Ubuntu .deb builds are only supported on Linux directly or on Windows through WSL.")


def run_command(command, *, capture_output=False, cwd=None, env=None):
    kwargs = {
        "check": False,
        "cwd": cwd,
        "env": env,
    }
    if capture_output:
        kwargs["capture_output"] = True
        kwargs["text"] = True
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(command, **kwargs)


def ensure_python_modules(module_names):
    missing_modules = [module_name for module_name in module_names if importlib.util.find_spec(module_name) is None]
    if missing_modules:
        joined = ", ".join(missing_modules)
        raise BuildError(f"The active Python runtime is missing required build modules: {joined}.")


def resolve_wsl_invocation_cwd():
    if os.name != "nt":
        return None
    anchor = REPO_ROOT.anchor or f"{Path.cwd().drive}\\"
    return anchor if anchor else None


def get_icon_source_path():
    for path in ICON_SOURCE_CANDIDATE_PATHS:
        if path.exists():
            return path
    raise FileNotFoundError("No icon source artwork found. Expected assets/icons/icon.png or assets/icons/icon.jpg.")


def sync_icon_assets():
    from PIL import Image

    source_path = get_icon_source_path()
    output_directory = source_path.parent

    with Image.open(source_path) as source_image:
        working_image = source_image.convert("RGBA")

        available_ico_sizes = []
        for size in ICON_RUNTIME_PNG_SIZES:
            output_path = output_directory / f"icon-{size}.png"
            resized_image = working_image.resize((size, size), Image.Resampling.LANCZOS)
            resized_image.save(output_path, format="PNG")
            available_ico_sizes.append((size, size))

        if working_image.width >= 128 and working_image.height >= 128:
            available_ico_sizes.append((128, 128))
        if working_image.width >= 256 and working_image.height >= 256:
            available_ico_sizes.append((256, 256))

        icon_ico_path = output_directory / "icon.ico"
        with icon_ico_path.open("w+b") as icon_ico_handle:
            working_image.save(icon_ico_handle, format="ICO", sizes=available_ico_sizes or ICON_ICO_SIZES)


def get_existing_build_data_paths():
    build_paths = []
    for source_path, destination_path in BUILD_DATA_PATHS:
        absolute_source_path = REPO_ROOT / source_path
        if absolute_source_path.exists():
            build_paths.append((str(absolute_source_path), destination_path))
    return build_paths


def prepare_sanitized_rates_asset(target):
    if not SANITIZED_RATES_SOURCE.exists():
        raise BuildError(
            f"Missing sanitized rates source at {SANITIZED_RATES_SOURCE}. "
            "Create rates_dummy.json before running build.py."
        )

    if target == WINDOWS_TARGET:
        staged_root = WINDOWS_BUILD_ROOT
    elif target == UBUNTU_TARGET:
        staged_root = UBUNTU_BUILD_ROOT
    else:
        raise BuildError(f"Unsupported target for sanitized rates staging: {target}")

    staged_directory = staged_root / "sanitized_data" / "data" / "config"
    staged_directory.mkdir(parents=True, exist_ok=True)
    staged_rates_path = staged_directory / "rates.json"
    shutil.copy2(SANITIZED_RATES_SOURCE, staged_rates_path)
    return staged_rates_path


def copy_artifact_to_public_variant_dist(artifact_path):
    source_path = Path(artifact_path)
    if not source_path.exists():
        raise BuildError(f"Expected artifact does not exist for public variant copy: {source_path}")

    PUBLIC_VARIANT_DIST_ROOT.mkdir(parents=True, exist_ok=True)
    destination_path = PUBLIC_VARIANT_DIST_ROOT / source_path.name
    shutil.copy2(source_path, destination_path)
    return destination_path


def write_sha256_checksum_file(artifact_path):
    artifact_path = Path(artifact_path)
    if not artifact_path.exists() or not artifact_path.is_file():
        raise BuildError(f"Cannot write checksum for missing artifact: {artifact_path}")

    digest = hashlib.sha256()
    with artifact_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            if not chunk:
                break
            digest.update(chunk)

    checksum_path = artifact_path.with_name(f"{artifact_path.name}.sha256")
    checksum_path.write_text(f"{digest.hexdigest()}  {artifact_path.name}\n", encoding="utf-8")
    return checksum_path


def write_sha256_checksum_if_exists(artifact_path):
    artifact_path = Path(artifact_path)
    if not artifact_path.exists() or not artifact_path.is_file():
        return None
    return write_sha256_checksum_file(artifact_path)


def _resolve_manifest_signing_key():
    env_key = os.environ.get(MARTIN_MANIFEST_SIGNING_KEY_ENV, "").strip()
    if env_key:
        return env_key, f"${MARTIN_MANIFEST_SIGNING_KEY_ENV}"
    vault_path = REPO_ROOT / ".vault"
    if vault_path.is_file():
        vault_key = vault_path.read_text(encoding="utf-8").strip()
        if vault_key:
            return vault_key, ".vault"
    return "", ""


def _build_manifest_signature(manifest_payload, signing_key_hex):
    from app.utils.crypto_utils import sign_data

    canonical_payload = {key: value for key, value in manifest_payload.items() if key != "signature"}
    canonical_bytes = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sign_data(signing_key_hex, canonical_bytes)


def refresh_manifest_hashes_for_build(module_only=False):
    signing_key_hex, signing_key_source = _resolve_manifest_signing_key()
    signing_enabled = bool(signing_key_hex)
    updated_manifest_paths = []
    unsigned_manifest_paths = []
    updated_artifact_count = 0

    try:
        from app.app_identity import load_version_from_main
        current_app_version = load_version_from_main()
    except Exception:
        current_app_version = None

    channel_by_name = {
        "manifest.json": "stable",
        "manifest_dev.json": "dev",
    }

    for manifest_path in MANIFEST_FILE_PATHS:
        if not manifest_path.exists():
            if not module_only and signing_enabled:
                from scripts.generate_manifest import generate_manifest

                generated = generate_manifest(
                    channel=channel_by_name.get(manifest_path.name, "stable"),
                    output_path=manifest_path,
                    private_key_hex=signing_key_hex,
                    repo_root=REPO_ROOT,
                    quiet=True,
                )
                updated_artifact_count += len(generated.get("artifacts", {}))
                updated_manifest_paths.append(manifest_path)
            continue

        with manifest_path.open("r", encoding="utf-8") as handle:
            manifest_payload = json.load(handle)

        artifacts = manifest_payload.get("artifacts")
        if not isinstance(artifacts, dict):
            raise BuildError(f"Manifest at {manifest_path} is missing a valid 'artifacts' object.")

        if current_app_version:
            manifest_payload["version"] = current_app_version

        updated_artifacts = {}
        for relative_path, artifact_meta in artifacts.items():
            if module_only and not is_module_manifest_artifact(relative_path):
                updated_artifacts[relative_path] = dict(artifact_meta) if isinstance(artifact_meta, dict) else {}
                continue

            artifact_path = REPO_ROOT / PurePosixPath(str(relative_path).replace("\\", "/"))
            if not artifact_path.exists() or not artifact_path.is_file():
                raise BuildError(
                    f"Manifest artifact path is missing from the repo: {relative_path} (referenced by {manifest_path.name})."
                )

            artifact_entry = dict(artifact_meta) if isinstance(artifact_meta, dict) else {}
            # NOTE: runtime verification in app/models/update_manager_model.py
            # uses the same app.update_integrity helper path as this build step.
            artifact_entry["sha256"] = compute_manifest_file_sha256(artifact_path, relative_path=relative_path)
            updated_artifacts[relative_path] = artifact_entry
            updated_artifact_count += 1

        manifest_payload["artifacts"] = updated_artifacts
        if signing_enabled:
            manifest_payload["signature"] = _build_manifest_signature(manifest_payload, signing_key_hex)
        elif "signature" in manifest_payload:
            unsigned_manifest_paths.append(manifest_path)

        temp_manifest_path = manifest_path.with_name(f"{manifest_path.name}.tmp")
        with open(temp_manifest_path, "w", encoding="utf-8") as handle:
            json.dump(manifest_payload, handle, indent=4)
            handle.write("\n")
        os.replace(temp_manifest_path, manifest_path)
        updated_manifest_paths.append(manifest_path)

    if updated_manifest_paths:
        print(
            "--- Refreshed manifest artifact hashes: "
            + ", ".join(path.name for path in updated_manifest_paths)
            + f" ({updated_artifact_count} entries) ---"
        )
    if signing_enabled and updated_manifest_paths:
        print(f"--- Re-signed manifest files with {signing_key_source}. ---")
    elif unsigned_manifest_paths:
        print(
            "--- Manifest signatures were not refreshed "
            f"(set ${MARTIN_MANIFEST_SIGNING_KEY_ENV} or provide .vault to re-sign). "
            "Use unsigned dev updates for local override-only workflows. ---"
        )


def verify_manifest_hashes_for_build(module_only=False):
    from app.utils.crypto_utils import verify_manifest

    validated_manifest_paths = []
    validated_artifact_count = 0
    for manifest_path in MANIFEST_FILE_PATHS:
        if not manifest_path.exists():
            continue
        with manifest_path.open("r", encoding="utf-8") as handle:
            manifest_payload = json.load(handle)
        validated_artifact_count += verify_manifest_artifacts_against_source(
            manifest_payload,
            REPO_ROOT,
            module_only=module_only,
        )
        if manifest_payload.get("signature"):
            if not verify_manifest(manifest_payload):
                raise RuntimeError(f"Ed25519 signature verification failed for {manifest_path.name}.")
        validated_manifest_paths.append(manifest_path.name)
    if validated_manifest_paths:
        print(
            "--- Verified manifest hashes and signatures: "
            + ", ".join(validated_manifest_paths)
            + f" ({validated_artifact_count} entries) ---"
        )


def refresh_and_verify_manifest_hashes_for_build(module_only=False):
    # Keep build-time hash generation and runtime integrity verification on the
    # same helper path. If one side changes, this pre-build check should fail.
    if not module_only:
        sync_managed_runtime_seed_files_for_build()
    refresh_manifest_hashes_for_build(module_only=module_only)
    try:
        verify_manifest_hashes_for_build(module_only=module_only)
    except RuntimeError as exc:
        raise BuildError(f"Manifest/source verification failed after hash refresh: {exc}") from exc


def _reset_windows_runtime_seed_targets(target_root):
    target_root = Path(target_root)
    target_root.mkdir(parents=True, exist_ok=True)

    def _make_writable(path):
        try:
            os.chmod(path, stat.S_IWRITE)
        except OSError:
            return

    def _remove_tree_with_retries(path_obj, retries=6, delay_sec=0.25):
        if not path_obj.exists():
            return
        for attempt in range(retries):
            try:
                shutil.rmtree(path_obj, onexc=lambda _func, failing_path, _exc_info: _make_writable(failing_path))
                return
            except FileNotFoundError:
                return
            except PermissionError:
                if attempt == retries - 1:
                    break
                time.sleep(delay_sec)
        raise BuildError(
            f"Could not clean runtime seed directory '{path_obj}'. "
            "Close any running app/build process using dist data and retry."
        )

    def _remove_file_with_retries(path_obj, retries=6, delay_sec=0.25):
        if not path_obj.exists() or path_obj.is_dir():
            return
        for attempt in range(retries):
            try:
                path_obj.unlink()
                return
            except FileNotFoundError:
                return
            except PermissionError:
                _make_writable(path_obj)
                if attempt == retries - 1:
                    break
                time.sleep(delay_sec)
        raise BuildError(
            f"Could not remove legacy runtime seed file '{path_obj}'. "
            "Close any running app/build process using dist data and retry."
        )

    config_root = target_root / "data" / "config"
    forms_root = target_root / "data" / "forms"
    _remove_tree_with_retries(config_root)
    _remove_tree_with_retries(forms_root)

    for legacy_file_name in WINDOWS_RUNTIME_LEGACY_FILES:
        legacy_path = target_root / legacy_file_name
        _remove_file_with_retries(legacy_path)


def _copy_seed_files(target_root, seed_files):
    copied_paths = []
    for source_path, relative_target_path in seed_files:
        if not source_path.exists():
            raise BuildError(f"Missing Windows runtime seed file: {source_path}")
        destination_path = target_root / relative_target_path
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, destination_path)
        copied_paths.append(destination_path)
    return copied_paths


def _write_seed_json(target_root, relative_target_path, payload):
    destination_path = Path(target_root) / relative_target_path
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    with open(destination_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")
    return destination_path


def seed_private_windows_runtime_files(target_root):
    target_root = Path(target_root)
    _reset_windows_runtime_seed_targets(target_root)

    copied_paths = _copy_seed_files(target_root, PRIVATE_WINDOWS_RUNTIME_SEED_FILES)

    forms_source_root = REPO_ROOT / "data" / "forms"
    if forms_source_root.exists():
        shutil.copytree(forms_source_root, target_root / "data" / "forms", dirs_exist_ok=True)
        copied_paths.append(target_root / "data" / "forms")

    return copied_paths


def seed_public_windows_runtime_files(target_root, sanitized_rates_path):
    target_root = Path(target_root)
    _reset_windows_runtime_seed_targets(target_root)

    copied_paths = _copy_seed_files(target_root, PUBLIC_WINDOWS_RUNTIME_SHARED_SEED_FILES)

    if sanitized_rates_path is not None:
        rates_destination_path = target_root / "data" / "config" / "rates.json"
        rates_destination_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sanitized_rates_path, rates_destination_path)
        copied_paths.append(rates_destination_path)

    copied_paths.append(_write_seed_json(target_root, Path("data") / "config" / "settings.json", {}))

    form_definitions_source = REPO_ROOT / "data" / "config" / "form_definitions.json"
    if form_definitions_source.exists():
        form_definitions_dest = target_root / "data" / "config" / "form_definitions.json"
        form_definitions_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(form_definitions_source, form_definitions_dest)
        copied_paths.append(form_definitions_dest)
    else:
        copied_paths.append(_write_seed_json(target_root, Path("data") / "config" / "form_definitions.json", {}))

    forms_source_root = REPO_ROOT / "data" / "forms"
    if forms_source_root.exists():
        shutil.copytree(forms_source_root, target_root / "data" / "forms", dirs_exist_ok=True)
        copied_paths.append(target_root / "data" / "forms")

    return copied_paths


def build_pyinstaller_args(target):
    if target == WINDOWS_TARGET:
        artifact_name = EXE_STEM
        work_path = WINDOWS_BUILD_ROOT / "work"
        spec_path = WINDOWS_BUILD_ROOT / "spec"
        dist_path = WINDOWS_DIST_ROOT
    elif target == UBUNTU_TARGET:
        artifact_name = DEB_PACKAGE_NAME
        work_path = UBUNTU_BUILD_ROOT / "work"
        spec_path = UBUNTU_BUILD_ROOT / "spec"
        dist_path = UBUNTU_APP_DIST_ROOT
    else:
        raise BuildError(f"Unsupported PyInstaller target: {target}")

    args = [
        str(REPO_ROOT / "main.py"),
        "--noconfirm",
        "--clean",
        "--name",
        artifact_name,
        "--workpath",
        str(work_path),
        "--specpath",
        str(spec_path),
        "--distpath",
        str(dist_path),
    ]

    if target == WINDOWS_TARGET:
        args.extend([
            "--onefile",
            "--windowed",
            "--icon",
            str(REPO_ROOT / "assets" / "icons" / "icon.ico"),
        ])
    elif target == UBUNTU_TARGET:
        args.extend(["--windowed"])

    for hiddenimport in HIDDENIMPORTS:
        args.extend(["--hidden-import", hiddenimport])

    for package_name in COLLECT_SUBMODULE_PACKAGES:
        args.extend(["--collect-submodules", package_name])

    for module_name in EXCLUDED_MODULES:
        args.extend(["--exclude-module", module_name])

    for source_path, destination_path in get_existing_build_data_paths():
        args.extend(["--add-data", f"{source_path}{os.pathsep}{destination_path}"])

    sanitized_rates_path = prepare_sanitized_rates_asset(target)
    args.extend(["--add-data", f"{sanitized_rates_path}{os.pathsep}{os.path.join('data', 'config')}"])

    return args


def remove_path(path, remove_readonly):
    if not os.path.exists(path):
        return
    if os.path.isdir(path):
        shutil.rmtree(path, onexc=remove_readonly)
        return
    os.chmod(path, stat.S_IWRITE)
    os.remove(path)


def scrub_preserved_runtime_state(base_dir, remove_readonly):
    removable_relative_paths = [
        "the_golden_standard",
        "app",
        *SENSITIVE_RUNTIME_PATHS,
    ]
    for relative_path in removable_relative_paths:
        remove_path(os.path.join(base_dir, relative_path), remove_readonly)


def build_remove_readonly_callback():
    def remove_readonly(_func, path, _exc_info):
        os.chmod(path, stat.S_IWRITE)
        if os.path.isdir(path):
            os.rmdir(path)
        else:
            os.remove(path)

    return remove_readonly


def clean_previous_builds(target):
    remove_readonly = build_remove_readonly_callback()

    if target == WINDOWS_TARGET and os.name == "nt" and not SKIP_TASKKILL:
        for exe_name in {EXE_NAME, LEGACY_EXE_NAME}:
            run_command(["taskkill", "/F", "/IM", exe_name], capture_output=True)

    target_paths = []
    if target == WINDOWS_TARGET:
        target_paths.extend([
            REPO_ROOT / "build" / EXE_STEM,
            WINDOWS_BUILD_ROOT,
            WINDOWS_DIST_ROOT / EXE_NAME,
            WINDOWS_DIST_ROOT / EXE_STEM,
        ])
        if not PRESERVE_DIST:
            target_paths.append(WINDOWS_DIST_ROOT)
    elif target == UBUNTU_TARGET:
        target_paths.append(UBUNTU_BUILD_ROOT)
        if PRESERVE_DIST:
            target_paths.extend([
                UBUNTU_APP_DIST_ROOT,
                UBUNTU_PACKAGE_ROOT,
            ])
        else:
            target_paths.append(UBUNTU_DIST_ROOT)
    else:
        raise BuildError(f"Unsupported cleanup target: {target}")

    for path in target_paths:
        remove_path(path, remove_readonly)

    if target == WINDOWS_TARGET and PRESERVE_DIST:
        scrub_preserved_runtime_state(os.path.abspath(WINDOWS_DIST_ROOT), remove_readonly)


def _archive_companion_checksum(source_path, target_path):
    checksum_source_path = f"{source_path}{CHECKSUM_SUFFIX}"
    if not os.path.exists(checksum_source_path):
        return
    checksum_target_path = f"{target_path}{CHECKSUM_SUFFIX}"
    os.makedirs(os.path.dirname(checksum_target_path), exist_ok=True)
    if os.path.exists(checksum_target_path):
        os.remove(checksum_target_path)
    shutil.move(checksum_source_path, checksum_target_path)


def _remove_archived_artifact_with_checksum(archive_path):
    if os.path.exists(archive_path):
        os.remove(archive_path)
    checksum_archive_path = f"{archive_path}{CHECKSUM_SUFFIX}"
    if os.path.exists(checksum_archive_path):
        os.remove(checksum_archive_path)


def _archive_versioned_artifacts(dist_dir, archive_dir_name, current_file_name, parse_version_name, max_archive_count):
    if not PRESERVE_DIST:
        return

    dist_dir = os.path.abspath(dist_dir)
    archive_dir = os.path.join(dist_dir, archive_dir_name)
    os.makedirs(archive_dir, exist_ok=True)

    for file_name in os.listdir(dist_dir):
        source_path = os.path.join(dist_dir, file_name)
        if not os.path.isfile(source_path):
            continue
        if file_name == current_file_name:
            continue
        version_text = parse_version_name(file_name)
        if version_text is None:
            continue

        target_path = os.path.join(archive_dir, file_name)
        if os.path.abspath(source_path) == os.path.abspath(target_path):
            continue
        _remove_archived_artifact_with_checksum(target_path)
        shutil.move(source_path, target_path)
        _archive_companion_checksum(source_path, target_path)

    archived_entries = []
    for file_name in os.listdir(archive_dir):
        archive_path = os.path.join(archive_dir, file_name)
        if not os.path.isfile(archive_path):
            continue
        version_text = parse_version_name(file_name)
        version_key = normalize_version(parse_version(version_text)) if version_text else None
        if version_key is None:
            continue
        archived_entries.append((version_key, file_name, archive_path))

    archived_entries.sort(key=lambda entry: entry[0], reverse=True)
    for _version_key, _file_name, archive_path in archived_entries[max_archive_count:]:
        _remove_archived_artifact_with_checksum(archive_path)


def archive_previous_windows_builds():
    _archive_versioned_artifacts(
        WINDOWS_DIST_ROOT,
        "Old_exe",
        EXE_NAME,
        parse_versioned_exe_name,
        MAX_OLD_EXE_ARCHIVE,
    )
    _archive_versioned_artifacts(
        PUBLIC_VARIANT_DIST_ROOT,
        "Old_exe",
        EXE_NAME,
        parse_versioned_exe_name,
        MAX_OLD_EXE_ARCHIVE,
    )


def archive_previous_ubuntu_builds(current_deb_name):
    _archive_versioned_artifacts(
        UBUNTU_DIST_ROOT,
        "Old_deb",
        current_deb_name,
        parse_versioned_deb_name,
        MAX_OLD_DEB_ARCHIVE,
    )
    _archive_versioned_artifacts(
        PUBLIC_VARIANT_DIST_ROOT,
        "Old_deb",
        current_deb_name,
        parse_versioned_deb_name,
        MAX_OLD_DEB_ARCHIVE,
    )


def resolve_desktop_icon_source_path():
    for candidate_name in ("icon-512.png", "icon.png", "icon-64.png", "icon.jpg"):
        candidate_path = REPO_ROOT / "assets" / "icons" / candidate_name
        if candidate_path.exists():
            return candidate_path
    raise BuildError("No desktop icon asset is available for the Ubuntu package.")


def build_ubuntu_extra_files():
    doc_root = PurePosixPath("usr") / "share" / "doc" / DEB_PACKAGE_NAME
    extra_files = []

    license_path = REPO_ROOT / "docs" / "legal" / "LICENSE.txt"
    if license_path.exists():
        extra_files.append(InstalledFile(license_path, doc_root / "LICENSE.txt"))

    readme_path = REPO_ROOT / "README.md"
    if readme_path.exists():
        extra_files.append(InstalledFile(readme_path, doc_root / "README.md"))

    return tuple(extra_files)


def ensure_command_available(command_name):
    if shutil.which(command_name) is None:
        raise BuildError(f"Required build command was not found on PATH: {command_name}")


def resolve_wsl_command_prefix(wsl_distro=None):
    command = ["wsl.exe"]
    if wsl_distro:
        command.extend(["-d", wsl_distro])
    return command


def build_default_wsl_repo_path():
    windows_path = PureWindowsPath(str(REPO_ROOT))
    drive = windows_path.drive.rstrip(":").lower()
    if not drive:
        return None

    path_parts = [part for part in windows_path.parts[1:] if part not in {"\\", "/"}]
    suffix = "/".join(path_parts)
    return f"/mnt/{drive}/{suffix}" if suffix else f"/mnt/{drive}"


def resolve_wsl_drive_mount():
    windows_path = PureWindowsPath(str(REPO_ROOT))
    drive = windows_path.drive.rstrip(":").lower()
    if not drive:
        return None
    return f"/mnt/{drive}"


def resolve_wsl_path(wsl_distro=None):
    ensure_command_available("wsl.exe")
    result = run_command(
        resolve_wsl_command_prefix(wsl_distro) + ["wslpath", "-a", str(REPO_ROOT)],
        capture_output=True,
        cwd=resolve_wsl_invocation_cwd(),
    )
    resolved_path = (result.stdout or "").strip()
    if resolved_path.startswith("/"):
        return resolved_path

    fallback_path = build_default_wsl_repo_path()
    if fallback_path:
        probe_result = run_command(
            resolve_wsl_command_prefix(wsl_distro) + ["bash", "-lc", f"test -d {shlex.quote(fallback_path)}"],
            capture_output=True,
            cwd=resolve_wsl_invocation_cwd(),
        )
        if probe_result.returncode == 0:
            stderr_text = (result.stderr or "").strip()
            if stderr_text:
                print(f"WSL path translation fallback in use: {stderr_text}")
            return fallback_path

        drive_mount = resolve_wsl_drive_mount()
        if drive_mount:
            mount_probe = run_command(
                resolve_wsl_command_prefix(wsl_distro) + ["bash", "-lc", f"test -d {shlex.quote(drive_mount)}"],
                capture_output=True,
                cwd=resolve_wsl_invocation_cwd(),
            )
            if mount_probe.returncode != 0:
                raise BuildError(
                    f"WSL is available, but the distro cannot access the drive that contains this workspace. "
                    f"Expected a mounted path at {drive_mount} for {REPO_ROOT}. Mount that drive inside WSL or clone the repo into the distro filesystem before building Ubuntu packages."
                )

    stderr_text = (result.stderr or result.stdout or "").strip()
    raise BuildError(f"Could not resolve the repository path inside WSL. {stderr_text}")


def invoke_ubuntu_build_via_wsl(wsl_distro=None):
    linux_repo_root = resolve_wsl_path(wsl_distro)
    pip_packages = " ".join(shlex.quote(package_name) for package_name in WSL_BUILD_PIP_PACKAGES)
    readme_hint = (
        f"See {README_BUILD_SECTION} for the supported native Ubuntu and Windows+WSL setup steps."
    )
    build_venv_root = shlex.quote(WSL_BUILD_VENV_ROOT)
    build_venv_python = shlex.quote(f"{WSL_BUILD_VENV_ROOT}/bin/python")
    build_venv_activate = shlex.quote(f"{WSL_BUILD_VENV_ROOT}/bin/activate")
    bash_script = (
        "set -euo pipefail; "
        f"cd {shlex.quote(linux_repo_root)}; "
        f"if [ -n \"${{{MARTIN_BUILD_PYTHON_ENV}:-}}\" ] && [ -x \"${{{MARTIN_BUILD_PYTHON_ENV}}}\" ]; then "
        "BUILD_PYTHON=\"${" + MARTIN_BUILD_PYTHON_ENV + "}\"; "
        "BUILD_ACTIVATE=$(dirname \"$BUILD_PYTHON\")/activate; "
        "if [ ! -f \"$BUILD_ACTIVATE\" ]; then "
        f"echo 'Could not locate an activation script next to the explicit MARTIN_BUILD_PYTHON path. {readme_hint}' >&2; exit 1; "
        "fi; "
        "echo \"Activating WSL build environment: $BUILD_ACTIVATE\"; "
        ". \"$BUILD_ACTIVATE\"; "
        "elif [ -x " + build_venv_python + " ]; then "
        f"echo 'Activating WSL build environment: {WSL_BUILD_VENV_ROOT}/bin/activate'; "
        ". " + build_venv_activate + "; "
        "elif command -v python3 >/dev/null 2>&1; then "
        "if ! python3 -m venv --help >/dev/null 2>&1; then "
        f"echo 'python3-venv is required to bootstrap the Ubuntu build environment. {readme_hint}' >&2; exit 1; "
        "fi; "
        "echo 'Creating WSL build virtual environment at .venv-linux ...'; "
        "\"$(command -v python3)\" -m venv " + build_venv_root + "; "
        f"echo 'Activating WSL build environment: {WSL_BUILD_VENV_ROOT}/bin/activate'; "
        ". " + build_venv_activate + "; "
        "else "
        f"echo 'No python3 runtime was found in the selected WSL distribution. {readme_hint}' >&2; exit 1; "
        "fi; "
        "if ! command -v python >/dev/null 2>&1; then "
        f"echo 'The WSL virtual environment did not expose a python command after activation. {readme_hint}' >&2; exit 1; "
        "fi; "
        "if ! python -c 'import PIL, PyQt6, PyInstaller, openpyxl' >/dev/null 2>&1; then "
        "echo 'Installing missing Ubuntu build Python packages into the selected WSL environment ...'; "
        "if ! python -m pip --version >/dev/null 2>&1; then "
        f"echo 'pip is not available in the selected WSL Python environment. {readme_hint}' >&2; exit 1; "
        "fi; "
        "if ! python -m pip install --upgrade pip setuptools wheel; then "
        f"echo 'Could not upgrade pip/setuptools/wheel in the selected WSL Python environment. {readme_hint}' >&2; exit 1; "
        "fi; "
        f"if ! python -m pip install {pip_packages}; then "
        f"echo 'Could not install the required Ubuntu build Python packages. {readme_hint}' >&2; exit 1; "
        "fi; "
        "fi; "
        "if ! command -v dpkg-deb >/dev/null 2>&1; then "
        f"echo 'dpkg-deb is required inside WSL to build the Ubuntu package. {readme_hint}' >&2; exit 1; fi; "
        "exec python build.py --target ubuntu --non-interactive"
    )
    command = resolve_wsl_command_prefix(wsl_distro) + ["bash", "-lc", bash_script]
    result = run_command(command, capture_output=True, cwd=resolve_wsl_invocation_cwd())
    if result.returncode != 0:
        distro_suffix = f" in WSL distro '{wsl_distro}'" if wsl_distro else " in WSL"
        failure_detail = (result.stderr or result.stdout or "").strip()
        detail_suffix = f" Details: {failure_detail}" if failure_detail else ""
        raise BuildError(
            "The Ubuntu build failed"
            f"{distro_suffix}. Confirm that the distro can access this repo and review {README_BUILD_SECTION} for the supported WSL/native Ubuntu setup steps.{detail_suffix}"
        )


def run_windows_build():
    refresh_and_verify_manifest_hashes_for_build(module_only=False)
    refresh_symbol_index()
    ensure_python_modules(REQUIRED_BUILD_MODULES)
    pyinstaller_main = importlib.import_module("PyInstaller.__main__")

    clean_previous_builds(WINDOWS_TARGET)
    sync_icon_assets()
    sanitized_rates_path = prepare_sanitized_rates_asset(WINDOWS_TARGET)
    pyinstaller_main.run(build_pyinstaller_args(WINDOWS_TARGET))

    built_executable_path = WINDOWS_DIST_ROOT / EXE_NAME
    if not built_executable_path.exists():
        raise BuildError(f"PyInstaller completed, but the Windows executable was not created at {built_executable_path}.")

    seed_private_windows_runtime_files(WINDOWS_DIST_ROOT)

    public_variant_executable_path = copy_artifact_to_public_variant_dist(built_executable_path)
    seed_public_windows_runtime_files(PUBLIC_VARIANT_DIST_ROOT, sanitized_rates_path)
    private_checksum_path = write_sha256_checksum_file(built_executable_path)
    public_checksum_path = write_sha256_checksum_file(public_variant_executable_path)

    archive_previous_windows_builds()

    print(f"\n--- Windows build complete with real runtime data seeded at {WINDOWS_DIST_ROOT / 'data' / 'config'} ---")
    print(f"--- Public variant copy with dummy runtime data: {public_variant_executable_path} ---")
    print(f"--- Private artifact checksum: {private_checksum_path} ---")
    print(f"--- Public artifact checksum: {public_checksum_path} ---")


def run_ubuntu_build_direct():
    refresh_and_verify_manifest_hashes_for_build(module_only=False)
    refresh_symbol_index()
    ensure_command_available("dpkg-deb")
    ensure_python_modules(REQUIRED_BUILD_MODULES)

    pyinstaller_main = importlib.import_module("PyInstaller.__main__")
    architecture = resolve_debian_architecture()
    deb_name = format_versioned_deb_name(APP_VERSION, architecture)

    clean_previous_builds(UBUNTU_TARGET)
    sync_icon_assets()
    pyinstaller_main.run(build_pyinstaller_args(UBUNTU_TARGET))

    bundle_root = UBUNTU_APP_DIST_ROOT / DEB_PACKAGE_NAME
    if not bundle_root.exists():
        raise BuildError(f"PyInstaller completed, but the Ubuntu app bundle was not created at {bundle_root}.")

    output_path = UBUNTU_DIST_ROOT / deb_name
    output_path.parent.mkdir(parents=True, exist_ok=True)

    package_config = build_default_package_config(
        bundle_source=bundle_root,
        icon_source=resolve_desktop_icon_source_path(),
        output_path=output_path,
        output_alias_paths=(UBUNTU_DIST_ROOT / LEGACY_DEB_NAME,),
        staging_root=UBUNTU_PACKAGE_ROOT,
        version=APP_VERSION,
        architecture=architecture,
        extra_files=build_ubuntu_extra_files(),
    )
    try:
        build_ubuntu_deb_package(package_config)
    except Exception as exc:
        raise BuildError(str(exc)) from exc

    public_variant_deb_path = copy_artifact_to_public_variant_dist(output_path)
    legacy_deb_path = UBUNTU_DIST_ROOT / LEGACY_DEB_NAME
    private_checksum_path = write_sha256_checksum_file(output_path)
    public_checksum_path = write_sha256_checksum_file(public_variant_deb_path)
    legacy_checksum_path = write_sha256_checksum_if_exists(legacy_deb_path)
    archive_previous_ubuntu_builds(deb_name)

    print(f"\n--- Ubuntu package complete. Check {output_path} ---")
    print(f"--- Public variant copy: {public_variant_deb_path} ---")
    print(f"--- Private artifact checksum: {private_checksum_path} ---")
    print(f"--- Public artifact checksum: {public_checksum_path} ---")
    if legacy_checksum_path is not None:
        print(f"--- Legacy alias checksum: {legacy_checksum_path} ---")


def run_target_build(target, host_platform, args):
    validate_target_for_host(target, host_platform)

    if target == ALL_TARGET:
        print("\n=== Building Windows artifact ===")
        run_windows_build()
        print("\n=== Building Ubuntu artifact ===")
        invoke_ubuntu_build_via_wsl(resolve_wsl_distro(args))
        return

    if target == WINDOWS_TARGET:
        run_windows_build()
        return

    if target == UBUNTU_TARGET and host_platform == WINDOWS_TARGET:
        invoke_ubuntu_build_via_wsl(resolve_wsl_distro(args))
        return

    if target == UBUNTU_TARGET:
        run_ubuntu_build_direct()
        return

    raise BuildError(f"Unsupported build target: {target}")


def main():
    ensure_repo_root()
    args = parse_args()
    if args.index_only:
        refresh_symbol_index()
        return
    if args.librarian_only:
        refresh_project_librarian()
        return
    if args.module_keys:
        refresh_and_verify_manifest_hashes_for_build(module_only=True)
        return

    host_platform = detect_host_platform()
    selected_target = resolve_target(args, host_platform)

    print(f"Host platform: {host_platform}")
    print(f"Selected target: {selected_target}")
    run_target_build(selected_target, host_platform, args)


if __name__ == "__main__":
    try:
        main()
    except BuildError as exc:
        print(f"Build failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc