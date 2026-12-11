import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from app import utils as path_utils
from app.data_handler_service import DataHandlerService
from app.form_definition_registry import DEFAULT_FORM_ID, FormDefinitionRegistry
from app.layout_config_service import LayoutConfigService
from app.models.layout_manager_model import LayoutManagerModel
from app.models.production_log_model import ProductionLogModel


class TestDecoupledFormEnginePhases1And2(unittest.TestCase):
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

    def test_package_paths_exposed_on_enriched_form_record(self):
        registry = FormDefinitionRegistry()
        active = registry.get_active_form()
        self.assertIsNotNone(active)
        self.assertEqual(active["id"], DEFAULT_FORM_ID)
        for key in (
            "package_dir",
            "form_path",
            "calculations_path",
            "shift_config_path",
            "lookups_path",
            "template_path",
        ):
            self.assertTrue(active.get(key), f"Expected '{key}' to be populated")
        self.assertTrue(active["form_path"].endswith(os.path.join("data", "forms", DEFAULT_FORM_ID, "form.json")))
        self.assertTrue(active["shift_config_path"].endswith("shift_config.json"))
        self.assertTrue(active["lookups_path"].endswith("lookups.json"))
        self.assertTrue(active["template_path"].endswith("template.xlsx"))

    def test_soft_delete_empty_state_and_restore_builtin_forms(self):
        registry = FormDefinitionRegistry()
        initial_forms = registry.list_forms()
        self.assertGreaterEqual(len(initial_forms), 1)

        # Soft-delete every visible form
        for form_record in list(initial_forms):
            result = registry.delete_form(form_record["id"])
            if form_record.get("built_in"):
                self.assertTrue(result["soft_deleted"])

        self.assertEqual(registry.list_forms(), [])
        self.assertIsNone(registry.get_active_form())
        self.assertIn(DEFAULT_FORM_ID, registry.get_hidden_builtin_forms())

        # LayoutConfigService and runtime models handle 0-form state without crashing
        layout_service = LayoutConfigService()
        self.assertIsNone(layout_service.get_active_form_info())
        self.assertEqual(layout_service.load_current(), (None, None))

        prod_model = ProductionLogModel()
        self.assertIsNone(prod_model.get_active_form_info())
        self.assertEqual(prod_model.layout_config.get("sections"), [])

        # Restore built-in forms
        restored = registry.restore_builtin_forms()
        self.assertIn(DEFAULT_FORM_ID, restored["restored_ids"])
        self.assertIsNotNone(restored["active_form"])
        self.assertEqual(registry.get_hidden_builtin_forms(), [])
        self.assertGreaterEqual(len(registry.list_forms()), 1)

    def test_migrate_legacy_forms_creates_bundle_and_backup(self):
        registry = FormDefinitionRegistry()
        result = registry.migrate_legacy_forms()

        self.assertIn(DEFAULT_FORM_ID, result["migrated_forms"])
        self.assertTrue(result["backup_dir"] and os.path.isdir(result["backup_dir"]))
        self.assertTrue(os.path.exists(os.path.join(result["backup_dir"], "form_definitions.json")))

        package_paths = registry.get_package_paths(DEFAULT_FORM_ID)
        self.assertTrue(os.path.isfile(package_paths["form_path"]))
        self.assertTrue(os.path.isfile(package_paths["calculations_path"]))

        active = registry.get_active_form()
        self.assertEqual(active["load_path"], package_paths["form_path"])

        # Second migration run is idempotent and skips already-migrated forms
        second_run = registry.migrate_legacy_forms()
        self.assertEqual(second_run["migrated_forms"], [])
        self.assertIn(DEFAULT_FORM_ID, second_run["skipped_forms"])

    def test_zero_defaults_policy_does_not_inject_production_or_downtime(self):
        registry = FormDefinitionRegistry()
        minimal_checklist = {
            "form_name": "Safety Checklist",
            "sections": [
                {
                    "id": "checklist_header",
                    "name": "Inspection Details",
                    "section_type": "single",
                    "behavior_profile": "header",
                    "fields_key": "header_fields",
                },
                {
                    "id": "inspection_items",
                    "name": "Checklist Items",
                    "section_type": "repeating",
                    "behavior_profile": "generic",
                    "fields_key": "inspection_row_fields",
                    "mapping_key": "inspection_mapping",
                },
            ],
            "header_fields": [
                {"id": "inspector", "label": "Inspector", "row": "0", "col": "0", "widget": "entry"},
            ],
            "inspection_row_fields": [
                {"id": "item_name", "label": "Item", "widget": "entry"},
                {"id": "passed", "label": "Passed", "widget": "checkbox"},
            ],
            "inspection_mapping": {"start_row": 5, "max_rows": 20, "columns": {"item_name": "A", "passed": "B"}},
        }
        created = registry.create_form("Safety Checklist", minimal_checklist, activate=True)

        # DataHandlerService must NOT inject production_row_fields or downtime_row_fields
        data_handler = DataHandlerService(form_id=created["id"])
        self.assertEqual([s["id"] for s in data_handler.config["sections"]], ["checklist_header", "inspection_items"])
        self.assertNotIn("production_row_fields", data_handler.config)
        self.assertNotIn("downtime_row_fields", data_handler.config)

        # ProductionLogModel must NOT inject production_row_fields or downtime_row_fields
        prod_model = ProductionLogModel()
        self.assertEqual([s["id"] for s in prod_model.layout_config["sections"]], ["checklist_header", "inspection_items"])
        self.assertNotIn("production_row_fields", prod_model.layout_config)
        self.assertNotIn("downtime_row_fields", prod_model.layout_config)

        # LayoutManagerModel must NOT inject DEFAULT_SECTIONS when sections is empty
        lm_model = LayoutManagerModel()
        normalized_empty = lm_model.normalize_config({"header_fields": []})
        self.assertEqual(normalized_empty.get("sections"), [])

    def test_pre_24_legacy_layout_without_sections_auto_migrates_for_loader_and_layout_manager(self):
        # Replace isolated layout_config.json with a legacy pre-2.4 schema (no sections or row fields)
        legacy_layout_path = os.path.join(
            self._temp_dir.name,
            "production-logging-center-glc",
            "data",
            "config",
            "layout_config.json",
        )
        legacy_payload = {
            "_license": "test",
            "template_path": "",
            "header_fields": [
                {"id": "date", "label": "Date", "row": "0", "col": "0", "widget": "entry"},
                {"id": "shift", "label": "Shift", "row": "0", "col": "2", "widget": "entry"},
            ],
            "production_mapping": {"start_row": 8, "max_rows": 25, "columns": {"part_number": "A"}},
            "downtime_mapping": {"start_row": 8, "max_rows": 25, "columns": {"dt_code": "K"}},
        }
        with open(legacy_layout_path, "w", encoding="utf-8") as handle:
            json.dump(legacy_payload, handle)

        # ProductionLogModel auto-migrates and loads all 3 sections
        prod_model = ProductionLogModel()
        section_ids = [s["id"] for s in prod_model.layout_config.get("sections", [])]
        self.assertEqual(section_ids, ["header", "production", "downtime"])
        self.assertTrue(prod_model.layout_config.get("production_row_fields"))
        self.assertTrue(prod_model.layout_config.get("downtime_row_fields"))

        # LayoutManagerModel loads and validates the migrated config without ValueError
        lm_model = LayoutManagerModel()
        cfg, source_path, _form_info = lm_model.load_current_config()
        self.assertTrue(source_path.endswith(os.path.join("data", "forms", DEFAULT_FORM_ID, "form.json")))
        self.assertEqual([s["id"] for s in cfg.get("sections", [])], ["header", "production", "downtime"])


class TestDecoupledFormEnginePhase3(unittest.TestCase):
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

    def test_safe_expression_standard_helpers(self):
        from app.safe_expression import SafeExpressionEvaluator

        ev = SafeExpressionEvaluator()
        shift_cfg = {
            "shift_1_anchor_mode": "start",
            "shift_1_reference_time": "0700",
            "shift_2_anchor_mode": "midpoint",
            "shift_2_reference_time": "1800",
        }
        rows = {
            "inspection": [
                {"item": "Valve", "qty": "4", "score": "90"},
                {"item": "Seal", "qty": "6", "score": "100"},
            ]
        }
        self.assertEqual(ev.evaluate_with_standard_helpers("julian_day(d)", names={"d": "2026-08-23"}), 235)
        self.assertEqual(
            ev.evaluate_with_standard_helpers("shift_start(s, h)", names={"s": "1", "h": "8"}, shift_config=shift_cfg),
            "0700",
        )
        self.assertEqual(
            ev.evaluate_with_standard_helpers("shift_end(s, h)", names={"s": "1", "h": "8"}, shift_config=shift_cfg),
            "1500",
        )
        self.assertEqual(
            ev.evaluate_with_standard_helpers("shift_start(s, h)", names={"s": "2", "h": "8"}, shift_config=shift_cfg),
            "1400",
        )
        self.assertEqual(
            ev.evaluate_with_standard_helpers("sum_column('inspection', 'qty')", section_rows=rows),
            10.0,
        )
        self.assertEqual(
            ev.evaluate_with_standard_helpers("count_rows('inspection')", section_rows=rows),
            2,
        )
        self.assertEqual(
            ev.evaluate_with_standard_helpers("avg_column('inspection', 'score')", section_rows=rows),
            95.0,
        )
        self.assertEqual(
            ev.evaluate_with_standard_helpers("'PASS' if x >= 90 else 'FAIL'", names={"x": 95}),
            "PASS",
        )

    def test_declarative_triggers_and_dynamic_override_attribute(self):
        prod_model = ProductionLogModel()
        custom_config = {
            "sections": [
                {
                    "id": "header",
                    "name": "Header",
                    "section_type": "single",
                    "behavior_profile": "header",
                    "fields_key": "header_fields",
                }
            ],
            "header_fields": [
                {"id": "log_date", "label": "Date", "widget": "entry"},
                {"id": "day_num", "label": "Day #", "widget": "entry"},
                {"id": "manual_mode", "label": "Manual Mode", "widget": "checkbox", "override_toggle": True},
            ],
        }
        calc_settings = prod_model.normalize_calculation_settings(
            {
                "triggers": [
                    {
                        "id": "calc_julian",
                        "on_field_change": "log_date",
                        "source_fields": ["log_date"],
                        "formula": "julian_day(log_date)",
                        "target_field": "day_num",
                        "skip_when_override": True,
                    }
                ]
            }
        )

        # Dynamic override disabled -> trigger runs
        self.assertFalse(prod_model.is_header_override_enabled({"manual_mode": False}, config=custom_config))
        updates = prod_model.evaluate_field_triggers(
            "log_date",
            {"log_date": "2026-08-23", "manual_mode": False},
            calculation_settings=calc_settings,
            config=custom_config,
        )
        self.assertEqual(updates.get("day_num"), 235)

        # Dynamic override enabled via custom field ID -> trigger skipped
        self.assertTrue(prod_model.is_header_override_enabled({"manual_mode": True}, config=custom_config))
        skipped = prod_model.evaluate_field_triggers(
            "log_date",
            {"log_date": "2026-08-23", "manual_mode": True},
            calculation_settings=calc_settings,
            config=custom_config,
        )
        self.assertEqual(skipped, {})

    def test_per_form_shift_config_json_persistence_and_data_handler_resolution(self):
        prod_model = ProductionLogModel()
        prod_model.save_shift_config(
            {
                "shift_1_anchor_mode": "start",
                "shift_1_reference_time": "0500",
            }
        )
        loaded = prod_model.load_shift_config()
        self.assertEqual(loaded.get("shift_1_reference_time"), "0500")

        handler = DataHandlerService(form_id=prod_model.form_id)
        normalized = handler.normalize_header_data(
            {"date": "2026-08-23", "shift": "1", "hours": "8", "header_override": "False"}
        )
        self.assertEqual(normalized.get("start_time"), "0500")
        self.assertEqual(normalized.get("end_time"), "1300")


class TestDecoupledFormEnginePhase4(unittest.TestCase):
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
                "QT_QPA_PLATFORM": "offscreen",
            },
            clear=False,
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)
        legacy_patch = mock.patch.object(path_utils, "legacy_external_base_paths", return_value=[])
        legacy_patch.start()
        self.addCleanup(legacy_patch.stop)

    def test_empty_state_and_restore_in_form_loader_qt_controller(self):
        from launcher import create_qt_application
        from app.controllers.production_log_qt_controller import ProductionLogQtController

        self._app = create_qt_application()
        registry = FormDefinitionRegistry()
        for form_record in list(registry.list_forms()):
            registry.delete_form(form_record["id"])

        controller = ProductionLogQtController()
        self.assertTrue(controller.view.empty_state_group.isVisibleTo(controller.view))
        self.assertFalse(controller.view.action_panel.isVisibleTo(controller.view))
        self.assertFalse(controller.view.metrics_container.isVisibleTo(controller.view))

        controller.restore_default_forms_from_empty_state()
        self.assertIsNotNone(controller.get_active_form_info())
        self.assertFalse(controller.view.empty_state_group.isVisibleTo(controller.view))
        self.assertTrue(controller.view.action_panel.isVisibleTo(controller.view))
        self.assertTrue(controller.view.metrics_container.isVisibleTo(controller.view))
        self.assertTrue(controller.view.balance_downtime_button.isVisibleTo(controller.view))

    def test_non_production_form_hides_eff_ghost_and_balance_downtime(self):
        from launcher import create_qt_application
        from app.controllers.production_log_qt_controller import ProductionLogQtController

        self._app = create_qt_application()
        registry = FormDefinitionRegistry()
        checklist = {
            "form_name": "Equipment Inspection",
            "sections": [
                {
                    "id": "header",
                    "name": "Inspection Header",
                    "section_type": "single",
                    "behavior_profile": "header",
                    "fields_key": "header_fields",
                },
                {
                    "id": "checks",
                    "name": "Checks",
                    "section_type": "repeating",
                    "behavior_profile": "generic",
                    "fields_key": "check_row_fields",
                    "mapping_key": "check_mapping",
                },
            ],
            "header_fields": [
                {"id": "inspector", "label": "Inspector", "row": "0", "col": "0", "widget": "entry"},
                {"id": "area", "label": "Area", "row": "0", "col": "2", "widget": "entry"},
            ],
            "check_row_fields": [
                {"id": "item", "label": "Item", "widget": "entry"},
                {"id": "ok", "label": "OK", "widget": "checkbox"},
            ],
            "check_mapping": {"start_row": 5, "max_rows": 20, "columns": {"item": "A", "ok": "B"}},
        }
        registry.create_form("Equipment Inspection", checklist, activate=True)

        controller = ProductionLogQtController()
        self.assertFalse(controller.view.efficiency_label.isVisibleTo(controller.view))
        self.assertFalse(controller.view.ghost_label.isVisibleTo(controller.view))
        self.assertFalse(controller.view.metrics_container.isVisibleTo(controller.view))
        self.assertFalse(controller.view.balance_downtime_button.isVisibleTo(controller.view))
        self.assertFalse(controller.view.tools_group.isVisibleTo(controller.view))

    def test_pluggable_lookup_resolution_local_overrides_global(self):
        prod_model = ProductionLogModel()
        package_paths = prod_model.form_registry.get_package_paths(prod_model.form_id)
        os.makedirs(package_paths["package_dir"], exist_ok=True)
        with open(package_paths["lookups_path"], "w", encoding="utf-8") as handle:
            json.dump({"rates": {"LOCAL-100": 350}, "check_types": {"A": "Visual"}}, handle)

        global_lookups_dir = os.path.join(
            self._temp_dir.name,
            "production-logging-center-glc",
            "data",
            "config",
            "lookups",
        )
        os.makedirs(global_lookups_dir, exist_ok=True)
        with open(os.path.join(global_lookups_dir, "equipment_list.json"), "w", encoding="utf-8") as handle:
            json.dump({"EQ-1": "Press Line 1"}, handle)

        self.assertEqual(prod_model.lookup_value("rates", "LOCAL-100"), 350)
        self.assertEqual(prod_model.lookup_value("check_types", "A"), "Visual")
        self.assertEqual(prod_model.lookup_value("equipment_list", "EQ-1"), "Press Line 1")


class TestDecoupledFormEnginePhase5(unittest.TestCase):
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
                "QT_QPA_PLATFORM": "offscreen",
            },
            clear=False,
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)
        legacy_patch = mock.patch.object(path_utils, "legacy_external_base_paths", return_value=[])
        legacy_patch.start()
        self.addCleanup(legacy_patch.stop)

    def test_global_registry_editor_multi_dataset_crud(self):
        from launcher import create_qt_application
        from app.controllers.rate_manager_qt_controller import RateManagerQtController

        self._app = create_qt_application()
        controller = RateManagerQtController()

        # Built-in datasets present and Delete Dataset disabled for built-ins
        dataset_ids = [d["id"] for d in controller.model.list_datasets()]
        self.assertIn("rates", dataset_ids)
        self.assertIn("downtime_codes", dataset_ids)
        self.assertFalse(controller.view.delete_dataset_button.isEnabled())

        # Create custom global dataset -> CRUD -> persist -> delete
        meta = controller.create_custom_dataset("Equipment List")
        self.assertEqual(meta["id"], "equipment_list")
        self.assertTrue(controller.view.delete_dataset_button.isEnabled())

        controller.model.add_rate("EQ-10", "Hydraulic Press")
        controller.refresh_table()
        self.assertEqual(controller.model.get_filtered_rates("hydraulic"), [("EQ-10", "Hydraulic Press")])

        # Verify persistence via ProductionLogModel lookup
        prod_model = ProductionLogModel()
        self.assertEqual(prod_model.lookup_value("equipment_list", "EQ-10"), "Hydraulic Press")

        # Switch to Downtime Codes and verify header labels adapt
        controller.on_dataset_selected("downtime_codes")
        self.assertEqual(controller.view.table.horizontalHeaderItem(0).text(), "Code")
        self.assertEqual(controller.view.table.horizontalHeaderItem(1).text(), "Description")

        # Delete custom dataset
        controller.on_dataset_selected("equipment_list")
        controller.delete_custom_dataset()
        self.assertNotIn("equipment_list", [d["id"] for d in controller.model.list_datasets()])
        self.assertEqual(controller.model.active_dataset_id, "rates")


class TestDecoupledFormEnginePhase6(unittest.TestCase):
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
                "QT_QPA_PLATFORM": "offscreen",
            },
            clear=False,
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)
        legacy_patch = mock.patch.object(path_utils, "legacy_external_base_paths", return_value=[])
        legacy_patch.start()
        self.addCleanup(legacy_patch.stop)

    def test_calculations_editor_update_settings_preserves_triggers(self):
        from app.models.production_log_calculations_model import ProductionLogCalculationsModel

        calc_model = ProductionLogCalculationsModel()
        calc_model.save_triggers(
            [
                {
                    "id": "t1",
                    "on_field_change": "date",
                    "source_fields": ["date"],
                    "formula": "julian_day(date)",
                    "target_field": "cast_date",
                }
            ]
        )
        flattened = calc_model.flatten_settings_for_form()
        calc_model.update_settings(flattened)
        self.assertEqual(len(calc_model.get_triggers()), 1)
        self.assertEqual(calc_model.get_triggers()[0]["target_field"], "cast_date")

    def test_duplicate_form_copies_companion_package_files(self):
        registry = FormDefinitionRegistry()
        registry.migrate_legacy_forms()
        prod_model = ProductionLogModel()
        prod_model.save_shift_config({"shift_1_anchor_mode": "start", "shift_1_reference_time": "0530"})
        src_paths = registry.get_package_paths(DEFAULT_FORM_ID)
        with open(src_paths["lookups_path"], "w", encoding="utf-8") as handle:
            json.dump({"custom": {"A": "1"}}, handle)

        duplicated = registry.duplicate_form(DEFAULT_FORM_ID, "Copied Shift Log")
        dst_paths = registry.get_package_paths(duplicated["id"])
        self.assertTrue(os.path.isfile(dst_paths["shift_config_path"]))
        self.assertTrue(os.path.isfile(dst_paths["lookups_path"]))
        self.assertTrue(os.path.isfile(dst_paths["calculations_path"]))

    def test_layout_manager_arbitrary_schema_validation_and_empty_state(self):
        from launcher import create_qt_application
        from app.controllers.layout_manager_qt_controller import LayoutManagerQtController

        lm_model = LayoutManagerModel()
        arbitrary_single = {
            "export_prefix": "Quick Check",
            "sections": [
                {
                    "id": "notes",
                    "name": "Notes",
                    "section_type": "single",
                    "behavior_profile": "generic",
                    "fields_key": "notes_fields",
                }
            ],
            "notes_fields": [{"id": "note_text", "label": "Note", "row": "0", "col": "0", "widget": "entry"}],
        }
        lm_model.validate_config(arbitrary_single)
        missing = lm_model.detect_missing_standard_fields(arbitrary_single)
        self.assertEqual(missing["header"], [])
        self.assertEqual(missing["production"], [])
        self.assertEqual(missing["downtime"], [])

        # Empty state in LayoutManagerQtController + Restore Packaged Forms
        self._app = create_qt_application()
        registry = FormDefinitionRegistry()
        for form_record in list(registry.list_forms()):
            registry.delete_form(form_record["id"])

        with tempfile.TemporaryDirectory() as state_dir:
            controller = LayoutManagerQtController(
                {
                    "state_path": os.path.join(state_dir, "state.json"),
                    "command_path": os.path.join(state_dir, "cmd.json"),
                    "theme": "darkly",
                }
            )
            self.assertEqual(controller.current_config, {})
            self.assertEqual(controller.forms, [])
            controller.restore_builtin_forms()
            self.assertGreaterEqual(len(controller.forms), 1)
            self.assertTrue(bool(controller.current_config))


class TestDecoupledFormEnginePhases7And8(unittest.TestCase):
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
                "QT_QPA_PLATFORM": "offscreen",
            },
            clear=False,
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)
        legacy_patch = mock.patch.object(path_utils, "legacy_external_base_paths", return_value=[])
        legacy_patch.start()
        self.addCleanup(legacy_patch.stop)

    def test_packaged_starter_forms_discovered_and_inspection_checklist_decoupled(self):
        from launcher import create_qt_application
        from app.controllers.production_log_qt_controller import ProductionLogQtController

        registry = FormDefinitionRegistry()
        form_ids = {f["id"] for f in registry.list_forms()}
        self.assertIn("temp_form_title", form_ids)
        self.assertIn("shift_activity_log", form_ids)
        self.assertIn("inspection_checklist", form_ids)

        registry.activate_form("inspection_checklist")
        self._app = create_qt_application()
        controller = ProductionLogQtController()
        self.assertEqual([s["id"] for s in controller.sections], ["header", "inspection_items"])
        self.assertFalse(controller.view.efficiency_label.isVisibleTo(controller.view))
        self.assertFalse(controller.view.ghost_label.isVisibleTo(controller.view))
        self.assertFalse(controller.view.balance_downtime_button.isVisibleTo(controller.view))

    def test_strict_config_driven_excel_export_and_import_round_trip(self):
        import openpyxl

        registry = FormDefinitionRegistry()
        registry.activate_form("inspection_checklist")
        handler = DataHandlerService(form_id="inspection_checklist")

        ui_data = {
            "header": {
                "inspection_date": "2026-12-11",
                "inspector": "Jamie",
                "equipment_id": "PRESS-04",
                "location": "North Bay",
            },
            "inspection_items": [
                {"checkpoint": "Emergency Stop", "result": "Pass", "notes": "Tested OK"},
                {"checkpoint": "Hydraulic Lines", "result": "Fail", "notes": "Minor seep at fitting"},
            ],
        }
        export_path = os.path.join(self._temp_dir.name, "inspection_roundtrip.xlsx")
        written = handler.export_to_template(ui_data, shift="", date_str="2026-12-11", target_path_override=export_path)
        self.assertTrue(os.path.isfile(written))

        wb = openpyxl.load_workbook(written)
        self.assertEqual(wb.sheetnames, ["Inspection Checklist"])
        wb.close()

        imported = handler.import_from_excel(written)
        self.assertEqual(imported["header"]["inspector"], "Jamie")
        self.assertEqual(imported["header"]["equipment_id"], "PRESS-04")
        self.assertEqual(len(imported["inspection_items"]), 2)
        self.assertEqual(imported["inspection_items"][0]["checkpoint"], "Emergency Stop")
        self.assertEqual(imported["inspection_items"][1]["result"], "Fail")


if __name__ == "__main__":
    unittest.main()
