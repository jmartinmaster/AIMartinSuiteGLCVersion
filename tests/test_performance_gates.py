import os
import shutil
import tempfile
import unittest
from unittest import mock

from app import utils as path_utils
from app.form_definition_registry import FormDefinitionRegistry, clear_form_registry_caches
from app.help_viewer_documents import read_help_document
from app.models.rate_manager_model import RateManagerModel
from app.module_registry import ModuleRegistry, clear_module_registry_cache
from app.theme_manager import clear_theme_caches, get_qt_stylesheet, get_theme_tokens


class TestPerformanceCachesAndInvalidation(unittest.TestCase):
    def setUp(self):
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)
        repo_config_dir = os.path.join(path_utils.source_root_path(), "data", "config")
        isolated_config_dir = os.path.join(
            self._temp_dir.name,
            "production-logging-center-glc",
            "data",
            "config",
        )
        shutil.copytree(repo_config_dir, isolated_config_dir)
        env_patch = mock.patch.dict(
            os.environ,
            {
                "XDG_DATA_HOME": self._temp_dir.name,
                "LOCALAPPDATA": self._temp_dir.name,
            },
            clear=False,
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)
        legacy_patch = mock.patch.object(path_utils, "legacy_external_base_paths", return_value=[])
        legacy_patch.start()
        self.addCleanup(legacy_patch.stop)
        clear_module_registry_cache()
        clear_theme_caches()
        clear_form_registry_caches()

    def test_module_registry_cache_reuses_parsed_payload(self):
        r1 = ModuleRegistry()
        m1 = r1.get_navigation_module_names()
        with mock.patch("app.module_registry.json.load", side_effect=AssertionError("Should hit cache")):
            r2 = ModuleRegistry()
            m2 = r2.get_navigation_module_names()
        self.assertEqual(m1, m2)
        self.assertGreater(len(m2), 0)

    def test_theme_manager_caches_tokens_and_stylesheet(self):
        t1 = get_theme_tokens("martin_modern_light")
        s1 = get_qt_stylesheet("martin_modern_light")
        with mock.patch("app.theme_manager._build_theme_tokens", side_effect=AssertionError("Should hit token cache")):
            t2 = get_theme_tokens("martin_modern_light")
            s2 = get_qt_stylesheet("martin_modern_light")
        self.assertEqual(t1, t2)
        self.assertEqual(s1, s2)
        # Mutating returned copy must not corrupt cache
        t2["accent"] = "#000000"
        self.assertNotEqual(get_theme_tokens("martin_modern_light")["accent"], "#000000")

    def test_form_registry_cache_invalidates_on_write(self):
        reg = FormDefinitionRegistry()
        first = reg.get_registry()
        self.assertIn("forms", first)
        created = reg.create_form(
            "Cache Test Form",
            {
                "export_prefix": "Cache Test",
                "sections": [
                    {
                        "id": "header",
                        "name": "Header",
                        "section_type": "single",
                        "behavior_profile": "header",
                        "fields_key": "header_fields",
                    }
                ],
                "header_fields": [{"id": "note", "label": "Note", "row": "0", "col": "0", "widget": "entry"}],
            },
        )
        second = reg.get_registry()
        self.assertIn(created["id"], {f["id"] for f in second["forms"]})

    def test_rate_manager_skips_noop_save_when_unchanged(self):
        model = RateManagerModel()
        result = model.save_data()
        self.assertTrue(result.get("skipped"))
        model.add_rate("TEST-PERF-1", "250")
        result_after = model.save_data()
        self.assertTrue(result_after.get("skipped"))

    def test_help_document_cache_returns_content(self):
        text1 = read_help_document("docs/help/user_guide.md")
        text2 = read_help_document("docs/help/user_guide.md")
        self.assertEqual(text1, text2)
        self.assertTrue(len(text1) > 20)


if __name__ == "__main__":
    unittest.main()
