import importlib
import sys
import types
import urllib.error
import unittest
from unittest.mock import patch


def _load_update_manager_model():
    # update_manager_model imports app_platform, which imports PIL at module load time.
    # These URL-construction tests never touch PIL APIs, so a minimal stub keeps the
    # import isolated without requiring the full imaging dependency in test envs.
    pil_module = types.ModuleType("PIL")
    image_module = types.ModuleType("PIL.Image")
    pil_module.Image = image_module
    with patch.dict(sys.modules, {"PIL": pil_module, "PIL.Image": image_module}):
        return importlib.import_module("app.models.update_manager_model")


update_manager_model = _load_update_manager_model()


class _MockContextManagerResponse:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestUpdateManagerModel(unittest.TestCase):
    def test_detect_branch_name_defaults_to_main_for_stable_channel(self):
        with patch.object(update_manager_model, "_load_external_settings_payload", return_value={"release_channel": "stable"}):
            self.assertEqual(update_manager_model._detect_branch_name(), "main")

    def test_detect_branch_name_uses_development_branch_for_dev_channel(self):
        with patch.object(update_manager_model, "_load_external_settings_payload", return_value={"release_channel": "dev"}):
            self.assertEqual(update_manager_model._detect_branch_name(), "Development")

    def test_detect_branch_name_falls_back_to_stable_for_unknown_channel(self):
        with patch.object(update_manager_model, "_load_external_settings_payload", return_value={"release_channel": "preview"}):
            self.assertEqual(update_manager_model._detect_branch_name(), "main")

    def test_build_raw_github_url_percent_encodes_spaced_artifact(self):
        url = update_manager_model._build_raw_github_url(
            "jmartinmaster",
            "AIMartinSuiteGLCVersion",
            "main",
            "dist/Production Logging Center_GLC_v2.4.4.exe",
        )

        self.assertIn("dist/Production%20Logging%20Center_GLC_v2.4.4.exe", url)
        self.assertNotIn("dist/Production Logging Center_GLC_v2.4.4.exe", url)

    def test_probe_remote_executable_uses_encoded_head_url(self):
        row = {
            "remote_version": "2.4.4",
            "remote_exe_name": "Production Logging Center_GLC_v2.4.4.exe",
        }

        with patch.object(
            update_manager_model.urllib.request,
            "urlopen",
            return_value=_MockContextManagerResponse(),
        ) as mock_urlopen:
            remote_path, resolved_name = update_manager_model.probe_remote_executable(
                {"owner": "jmartinmaster", "repo": "AIMartinSuiteGLCVersion"},
                "main",
                row,
                "exe",
                lambda version_text: f"Production Logging Center_GLC_v{version_text}.exe",
            )

            self.assertEqual(remote_path, "dist/Production Logging Center_GLC_v2.4.4.exe")
            self.assertEqual(resolved_name, "Production Logging Center_GLC_v2.4.4.exe")

            mock_urlopen.assert_called_once()
            request = mock_urlopen.call_args.args[0]
            self.assertEqual(request.get_method(), "HEAD")
            self.assertIn(
                "dist/Production%20Logging%20Center_GLC_v2.4.4.exe",
                request.full_url,
            )
            self.assertNotIn(
                "dist/Production Logging Center_GLC_v2.4.4.exe",
                request.full_url,
            )

    def test_probe_remote_executable_falls_back_to_variants_public_path(self):
        row = {
            "remote_version": "2.4.7",
            "remote_exe_name": "Production Logging Center_GLC_v2.4.7.exe",
        }
        not_found = urllib.error.HTTPError(
            url="https://raw.githubusercontent.com/example",
            code=404,
            msg="Not Found",
            hdrs=None,
            fp=None,
        )
        requests = []

        def _mock_urlopen(request, timeout=15):
            requests.append(request.full_url)
            if len(requests) == 1:
                raise not_found
            return _MockContextManagerResponse()

        with patch.object(update_manager_model.urllib.request, "urlopen", side_effect=_mock_urlopen):
            remote_path, resolved_name = update_manager_model.probe_remote_executable(
                {"owner": "jmartinmaster", "repo": "AIMartinSuiteGLCVersion"},
                "main",
                row,
                "exe",
                lambda version_text: f"Production Logging Center_GLC_v{version_text}.exe",
            )

        self.assertEqual(
            remote_path,
            "dist/variants/public/Production Logging Center_GLC_v2.4.7.exe",
        )
        self.assertEqual(resolved_name, "Production Logging Center_GLC_v2.4.7.exe")
        self.assertEqual(len(requests), 2)
        self.assertIn(
            "dist/Production%20Logging%20Center_GLC_v2.4.7.exe",
            requests[0],
        )
        self.assertIn(
            "dist/variants/public/Production%20Logging%20Center_GLC_v2.4.7.exe",
            requests[1],
        )

    def test_evaluate_stable_update_entry_marks_downgrade_when_local_is_newer(self):
        entry = {
            "relative_path": "launcher.py",
            "module_name": "Dispatcher Core",
            "local_version": "2.5.1",
        }
        remote_text = '__module_name__ = "Dispatcher Core"\n__version__ = "2.5.0"\n'

        row = update_manager_model.evaluate_stable_update_entry(
            entry,
            remote_text,
            "EXE",
            lambda version_text: f"Production Logging Center_GLC_v{version_text}.exe",
            allow_odd_patch=True,
        )

        self.assertEqual(row["status"], "Local version is newer than stable")
        self.assertFalse(row["update_available"])
        self.assertTrue(row["downgrade_available"])

    def test_evaluate_stable_update_entry_marks_update_when_remote_is_newer(self):
        entry = {
            "relative_path": "launcher.py",
            "module_name": "Dispatcher Core",
            "local_version": "2.5.0",
        }
        remote_text = '__module_name__ = "Dispatcher Core"\n__version__ = "2.5.1"\n'

        row = update_manager_model.evaluate_stable_update_entry(
            entry,
            remote_text,
            "EXE",
            lambda version_text: f"Production Logging Center_GLC_v{version_text}.exe",
            allow_odd_patch=True,
        )

        self.assertTrue(row["update_available"])
        self.assertFalse(row["downgrade_available"])

    def test_generate_and_verify_signed_manifest_round_trip(self):
        import tempfile
        from pathlib import Path
        from cryptography.hazmat.primitives.asymmetric import ed25519
        from cryptography.hazmat.primitives import serialization
        from scripts.generate_manifest import generate_manifest, verify_existing_manifest

        private_key = ed25519.Ed25519PrivateKey.generate()
        priv_hex = private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        ).hex()
        pub_hex = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        ).hex()

        repo_root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_path = Path(tmp_dir) / "manifest_test.json"
            manifest = generate_manifest(
                channel="dev",
                output_path=out_path,
                private_key_hex=priv_hex,
                repo_root=repo_root,
                public_key_hex=pub_hex,
                quiet=True,
            )
            self.assertEqual(manifest["release_channel"], "dev")
            self.assertTrue(manifest.get("signature"))
            self.assertGreater(len(manifest.get("artifacts", {})), 10)
            verified_count = verify_existing_manifest(out_path, repo_root=repo_root, public_key_hex=pub_hex)
            self.assertEqual(verified_count, len(manifest["artifacts"]))

    def test_verify_remote_manifest_uses_dev_manifest_on_dev_channel(self):
        import json
        from unittest import mock

        model = update_manager_model.UpdateManagerModel()
        requested_paths = []

        def fake_fetch(_remote_info, _branch_name, relative_path, timeout=15):
            requested_paths.append(relative_path)
            return json.dumps({"version": "2.5.3", "release_channel": "dev", "artifacts": {}, "signature": "abc"})

        with mock.patch.object(model, "load_settings", return_value={"release_channel": "dev", "allow_unsigned_dev_updates": True}):
            with mock.patch.object(update_manager_model, "fetch_remote_payload_text", side_effect=fake_fetch):
                result = model.verify_remote_manifest(("jmartinmaster", "AIMartinSuiteGLCVersion"), "Development")

        self.assertEqual(requested_paths, ["manifest_dev.json"])
        self.assertEqual(result["release_channel"], "dev")


if __name__ == "__main__":
    unittest.main()
