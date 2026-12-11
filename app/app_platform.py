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
__module_name__ = "App Platform"
__version__ = "1.0.0"

import base64
import ctypes
import os
import shutil
import subprocess
import sys
from ctypes import wintypes

from PIL import Image

try:
    from PyQt6.QtGui import QIcon
except ImportError:
    QIcon = None

from app.app_identity import APP_NAME, LEGACY_EXE_NAME, normalize_version, parse_version, parse_versioned_exe_name
from app.app_logging import log_exception
from app.utils import resource_path

WINDOWS_APP_ID = "JamieMartin.TheMartinSuite.GLC"
APP_ICON_RELATIVE_PATH = "assets/icons/icon.ico"
APP_ICON_IMAGE_RELATIVE_PATHS = [
    "assets/icons/icon-16.png",
    "assets/icons/icon-24.png",
    "assets/icons/icon-32.png",
    "assets/icons/icon-48.png",
    "assets/icons/icon-64.png",
]
APP_ICON_SOURCE_RELATIVE_PATHS = [
    "assets/icons/icon.png",
    "assets/icons/icon.jpg",
]
SPLASH_LOGO_RELATIVE_PATH = "assets/images/splash-logo.png"
WM_SETICON = 0x0080
WM_GETICON = 0x007F
ICON_SMALL = 0
ICON_BIG = 1
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
LR_DEFAULTSIZE = 0x0040
GCLP_HICON = -14
GCLP_HICONSM = -34
RUNTIME_PLATFORM_WINDOWS = "windows"
RUNTIME_PLATFORM_UBUNTU = "ubuntu"
RUNTIME_PLATFORM_OTHER = "other"


def get_runtime_platform():
    if sys.platform.startswith("win"):
        return RUNTIME_PLATFORM_WINDOWS
    if sys.platform.startswith("linux"):
        return RUNTIME_PLATFORM_UBUNTU
    return RUNTIME_PLATFORM_OTHER


def is_windows_runtime():
    return get_runtime_platform() == RUNTIME_PLATFORM_WINDOWS


def is_ubuntu_runtime():
    return get_runtime_platform() == RUNTIME_PLATFORM_UBUNTU


def get_platform_update_artifact_kind():
    if is_windows_runtime():
        return "exe"
    if is_ubuntu_runtime():
        return "deb"
    return "release"


def get_platform_update_artifact_label():
    artifact_kind = get_platform_update_artifact_kind()
    if artifact_kind == "exe":
        return "Windows EXE"
    if artifact_kind == "deb":
        return "Ubuntu DEB"
    return "Release Artifact"


def open_with_system_default(target_path):
    if is_windows_runtime():
        os.startfile(target_path)
        return

    opener = "xdg-open" if is_ubuntu_runtime() else "open" if sys.platform == "darwin" else None
    if opener is None:
        raise RuntimeError(f"No system opener is configured for platform {sys.platform}.")

    subprocess.Popen(
        [opener, target_path],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def get_obsolete_local_executables(current_exe_path, current_version):
    if not getattr(sys, "frozen", False):
        return []

    current_version_parts = normalize_version(parse_version(current_version))
    if current_version_parts is None:
        return []

    current_name = os.path.basename(current_exe_path)
    current_directory = os.path.dirname(current_exe_path)
    obsolete_entries = []

    try:
        directory_entries = os.listdir(current_directory)
    except OSError:
        return []

    for file_name in directory_entries:
        if file_name.lower() == current_name.lower() or not file_name.lower().endswith(".exe"):
            continue

        file_path = os.path.join(current_directory, file_name)
        if not os.path.isfile(file_path):
            continue

        if file_name.lower() == LEGACY_EXE_NAME.lower():
            obsolete_entries.append({
                "name": file_name,
                "path": file_path,
                "version": "Legacy",
            })
            continue

        version_text = parse_versioned_exe_name(file_name)
        candidate_version = normalize_version(parse_version(version_text)) if version_text else None
        if candidate_version is None or candidate_version >= current_version_parts:
            continue

        obsolete_entries.append({
            "name": file_name,
            "path": file_path,
            "version": version_text,
        })

    return sorted(
        obsolete_entries,
        key=lambda entry: (
            0 if entry["version"] == "Legacy" else 1,
            normalize_version(parse_version(entry["version"])) or (0, 0, 0),
        ),
    )


def get_work_area_insets(root):
    right_inset = 0
    bottom_inset = 0
    if sys.platform.startswith("win"):
        try:
            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
                right_inset = max(0, root.winfo_screenwidth() - rect.right)
                bottom_inset = max(0, root.winfo_screenheight() - rect.bottom)
        except Exception:
            pass
    return right_inset, bottom_inset


def apply_windows_app_id():
    if not sys.platform.startswith("win"):
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_ID)
    except Exception:
        pass


def retarget_pinned_taskbar_shortcuts(current_executable, current_version, shortcuts_directory=None):
    if not sys.platform.startswith("win"):
        return 0

    executable_path = os.path.abspath(current_executable)
    if not parse_versioned_exe_name(os.path.basename(executable_path)):
        return 0

    version_parts = parse_version(current_version)
    if version_parts is None:
        raise ValueError(f"Invalid application version: {current_version!r}")

    if shortcuts_directory is None:
        app_data = os.environ.get("APPDATA")
        if not app_data:
            return 0
        shortcuts_directory = os.path.join(
            app_data,
            "Microsoft",
            "Internet Explorer",
            "Quick Launch",
            "User Pinned",
            "TaskBar",
        )
    if not os.path.isdir(shortcuts_directory):
        return 0

    powershell = shutil.which("powershell.exe")
    if not powershell:
        raise FileNotFoundError("Windows PowerShell was not found")

    encoded_values = [
        base64.b64encode(value.encode("utf-8")).decode("ascii")
        for value in (executable_path, os.path.abspath(shortcuts_directory), APP_NAME)
    ]
    target_path_b64, shortcuts_directory_b64, app_name_b64 = encoded_values
    version_text = ".".join(str(part) for part in normalize_version(version_parts))
    script = f"""
$ErrorActionPreference = 'Stop'
$targetPath = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{target_path_b64}'))
$shortcutsDirectory = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{shortcuts_directory_b64}'))
$appName = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{app_name_b64}'))
$targetVersion = [version]'{version_text}'
$targetDirectory = [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($targetPath))
$pattern = '^' + [regex]::Escape($appName) + '_v(?<version>\\d+\\.\\d+(?:\\.\\d+)?)\\.exe$'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class MartinShellNotify {{
    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    public static extern void SHChangeNotify(uint eventId, uint flags, string item, IntPtr item2);
}}
'@
$shell = New-Object -ComObject WScript.Shell
$updated = 0
foreach ($shortcutFile in Get-ChildItem -LiteralPath $shortcutsDirectory -Filter '*.lnk' -File) {{
    $shortcut = $shell.CreateShortcut($shortcutFile.FullName)
    $oldTarget = $shortcut.TargetPath
    if ([string]::IsNullOrWhiteSpace($oldTarget)) {{ continue }}
    $match = [regex]::Match([IO.Path]::GetFileName($oldTarget), $pattern, [Text.RegularExpressions.RegexOptions]::IgnoreCase)
    if (!$match.Success) {{ continue }}
    $oldFullPath = [IO.Path]::GetFullPath($oldTarget)
    $oldDirectory = [IO.Path]::GetDirectoryName($oldFullPath)
    if (![string]::Equals($oldDirectory, $targetDirectory, [StringComparison]::OrdinalIgnoreCase)) {{ continue }}
    $oldVersionText = $match.Groups['version'].Value
    if ($oldVersionText.Split('.').Count -eq 2) {{ $oldVersionText += '.0' }}
    if ([version]$oldVersionText -ge $targetVersion) {{ continue }}
    $iconMatch = [regex]::Match($shortcut.IconLocation, '^(?<path>.*?),(?<index>-?\\d+)$')
    if ($iconMatch.Success -and [string]::Equals($iconMatch.Groups['path'].Value, $oldFullPath, [StringComparison]::OrdinalIgnoreCase)) {{
        $shortcut.IconLocation = $targetPath + ',' + $iconMatch.Groups['index'].Value
    }}
    $shortcut.TargetPath = $targetPath
    $shortcut.WorkingDirectory = $targetDirectory
    $shortcut.Save()
    [MartinShellNotify]::SHChangeNotify(0x00002000, 0x0005, $shortcutFile.FullName, [IntPtr]::Zero)
    $updated++
}}
[Console]::Out.Write($updated)
"""
    encoded_script = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    result = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded_script],
        capture_output=True,
        text=True,
        timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"Could not update pinned taskbar shortcuts: {details}")
    try:
        return int(result.stdout.strip() or "0")
    except ValueError as exc:
        raise RuntimeError("Could not read the taskbar shortcut update result") from exc


def apply_windows_window_icons(root):
    if not sys.platform.startswith("win"):
        return

    icon_path = resource_path(APP_ICON_RELATIVE_PATH)
    if not os.path.exists(icon_path):
        return

    try:
        root.update_idletasks()
        hwnd = root.winfo_id()
        if not hwnd:
            return

        user32 = ctypes.windll.user32
        small_icon = user32.LoadImageW(None, icon_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        big_icon = user32.LoadImageW(None, icon_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE | LR_DEFAULTSIZE)

        if small_icon:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, small_icon)
            user32.SetClassLongPtrW(hwnd, GCLP_HICONSM, small_icon)
        if big_icon:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, big_icon)
            user32.SetClassLongPtrW(hwnd, GCLP_HICON, big_icon)

        root._windows_small_icon_handle = small_icon
        root._windows_big_icon_handle = big_icon
    except Exception as exc:
        log_exception("apply_windows_window_icons", exc)


def convert_png_to_ico(png_paths, output_ico_path):
    try:
        images = [Image.open(png_path) for png_path in png_paths if os.path.exists(png_path)]
        if images:
            images[0].save(output_ico_path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
            return True
        log_exception("convert_png_to_ico", "No valid PNG files found to convert.")
        return False
    except Exception as exc:
        log_exception("convert_png_to_ico", exc)
        return False


def resolve_app_icon_path(preferred_path=None):
    candidate_paths = []
    if preferred_path:
        candidate_paths.append(str(preferred_path))
    candidate_paths.append(APP_ICON_RELATIVE_PATH)
    candidate_paths.extend(APP_ICON_IMAGE_RELATIVE_PATHS)
    candidate_paths.extend(APP_ICON_SOURCE_RELATIVE_PATHS)

    for candidate in candidate_paths:
        resolved_candidate = candidate if os.path.exists(candidate) else resource_path(candidate)
        if os.path.exists(resolved_candidate):
            return resolved_candidate
    return None


def apply_app_icon(window, icon_path=APP_ICON_SOURCE_RELATIVE_PATHS[0]):
    resolved_icon_path = resolve_app_icon_path(icon_path)
    if not resolved_icon_path:
        log_exception("apply_app_icon", f"Icon file not found: {icon_path}")
        return False

    if QIcon is None:
        raise RuntimeError("PyQt6 is required to apply the live app icon. The legacy Tk icon loader was removed in Phase 9.")

    icon = QIcon(resolved_icon_path)
    if icon.isNull():
        log_exception("apply_app_icon", f"Failed to load icon from {resolved_icon_path}")
        return False

    set_window_icon = getattr(window, "setWindowIcon", None)
    if callable(set_window_icon):
        set_window_icon(icon)
        return True

    raise RuntimeError(
        "apply_app_icon only supports PyQt6 application/window targets in the live Phase 9 runtime."
    )