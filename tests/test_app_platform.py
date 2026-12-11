import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from app.app_identity import format_versioned_exe_name
from app.app_platform import retarget_pinned_taskbar_shortcuts


POWERSHELL = shutil.which("powershell.exe")


def _run_powershell(script):
    encoded_script = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded_script],
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )


def _create_shortcut(shortcut_path, target_path, arguments=""):
    values = [
        base64.b64encode(value.encode("utf-8")).decode("ascii")
        for value in (shortcut_path, target_path, arguments)
    ]
    shortcut_b64, target_b64, arguments_b64 = values
    _run_powershell(
        f"""
$shortcutPath = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{shortcut_b64}'))
$targetPath = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{target_b64}'))
$arguments = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{arguments_b64}'))
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $targetPath
$shortcut.IconLocation = $targetPath + ',0'
$shortcut.Arguments = $arguments
$shortcut.Save()
"""
    )


def _read_shortcut(shortcut_path):
    encoded_path = base64.b64encode(shortcut_path.encode("utf-8")).decode("ascii")
    result = _run_powershell(
        f"""
$shortcutPath = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded_path}'))
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcutPath)
[Console]::Out.Write((ConvertTo-Json -Compress -InputObject @($shortcut.TargetPath, $shortcut.Arguments, $shortcut.IconLocation)))
"""
    )
    return json.loads(result.stdout)


@unittest.skipUnless(sys.platform.startswith("win") and POWERSHELL, "Requires Windows PowerShell and Windows shortcut support")
class TestTaskbarPinRetargeting(unittest.TestCase):
    def test_retargets_older_app_pins_only_and_preserves_arguments(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            install_dir = os.path.join(temp_dir, "Old_exe")
            shortcuts_dir = os.path.join(temp_dir, "TaskBar")
            os.makedirs(install_dir)
            os.makedirs(shortcuts_dir)

            old_exe = os.path.join(install_dir, format_versioned_exe_name("2.5.3"))
            current_exe = os.path.join(install_dir, format_versioned_exe_name("2.5.9"))
            newer_exe = os.path.join(install_dir, format_versioned_exe_name("2.6.0"))
            unrelated_exe = os.path.join(install_dir, "OtherApplication.exe")
            for executable in (old_exe, current_exe, newer_exe, unrelated_exe):
                with open(executable, "wb") as file:
                    file.write(b"")

            old_pin = os.path.join(shortcuts_dir, "old.lnk")
            newer_pin = os.path.join(shortcuts_dir, "newer.lnk")
            unrelated_pin = os.path.join(shortcuts_dir, "unrelated.lnk")
            _create_shortcut(old_pin, old_exe, "--module about")
            _create_shortcut(newer_pin, newer_exe)
            _create_shortcut(unrelated_pin, unrelated_exe)

            updated_count = retarget_pinned_taskbar_shortcuts(current_exe, "2.5.9", shortcuts_dir)

            self.assertEqual(updated_count, 1)
            self.assertEqual(_read_shortcut(old_pin), [current_exe, "--module about", f"{current_exe},0"])
            self.assertEqual(_read_shortcut(newer_pin), [newer_exe, "", f"{newer_exe},0"])
            self.assertEqual(_read_shortcut(unrelated_pin), [unrelated_exe, "", f"{unrelated_exe},0"])


if __name__ == "__main__":
    unittest.main()
