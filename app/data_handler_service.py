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
import json
import math
import os
import re
import shutil
from copy import deepcopy
from datetime import date, datetime
from html.parser import HTMLParser

import openpyxl

from app.downtime_codes import get_code_number, normalize_code_value
from app.external_data_registry import ExternalDataRegistry
from app.form_definition_registry import FormDefinitionRegistry
from app.production_log_roles import HEADER_DERIVED_ROLES, PRODUCTION_IMPORT_LABEL_ROLES, get_default_row_field_id, normalize_role_name, resolve_header_field_role, resolve_row_field_role
from app.safe_expression import SafeExpressionEvaluator
from app.utils import ensure_external_data_directory, external_path, local_or_resource_path, resource_path

__module_name__ = "Data Handler"
__version__ = "1.2.1"

DEFAULT_SHIFT_TIME_SETTINGS = {
    "shift_total_rounding": "nearest",
    "shift_1_anchor_mode": "start",
    "shift_1_reference_time": "0600",
    "shift_2_anchor_mode": "midpoint",
    "shift_2_reference_time": "1800",
    "shift_3_anchor_mode": "end",
    "shift_3_reference_time": "0600",
}
DEFAULT_SECTIONS = (
    {
        "id": "header",
        "name": "Header Fields",
        "description": "Single-record header fields",
        "fields_key": "header_fields",
        "section_type": "single",
        "behavior_profile": "header",
    },
    {
        "id": "production",
        "name": "Production Row Fields",
        "description": "Repeating production rows",
        "fields_key": "production_row_fields",
        "mapping_key": "production_mapping",
        "section_type": "repeating",
        "behavior_profile": "production",
        "default_max_rows": 50,
    },
    {
        "id": "downtime",
        "name": "Downtime Row Fields",
        "description": "Repeating downtime rows",
        "fields_key": "downtime_row_fields",
        "mapping_key": "downtime_mapping",
        "section_type": "repeating",
        "behavior_profile": "downtime",
        "default_max_rows": 25,
    },
)
DEFAULT_REPEATING_SECTION_MAX_ROWS = 25
DEFAULT_PRODUCTION_ROW_FIELDS = [
    {
        "id": "shop_order",
        "role": "job_order",
        "label": "Shop Order",
        "widget": "entry",
        "width": 15,
        "open_row_trigger": True,
        "user_input": True,
    },
    {
        "id": "part_number",
        "role": "part_number",
        "label": "Part Number",
        "widget": "entry",
        "width": 15,
        "math_trigger": True,
        "open_row_trigger": True,
        "user_input": True,
    },
    {
        "id": "rate_lookup",
        "role": "rate_value",
        "label": "Rate",
        "widget": "entry",
        "width": 12,
        "lookup_source": "part_number_rate",
        "lookup_key_role": "part_number",
        "override_toggle_role": "rate_override_toggle",
        "math_trigger": True,
        "readonly": True,
        "derived": True,
    },
    {
        "id": "rate_override_enabled",
        "role": "rate_override_toggle",
        "label": "Override",
        "widget": "checkbutton",
        "toggle_target_role": "rate_value",
        "default": False,
    },
    {
        "id": "molds",
        "role": "mold_count",
        "label": "Molds",
        "widget": "entry",
        "width": 10,
        "math_trigger": True,
        "open_row_trigger": True,
        "user_input": True,
    },
    {
        "id": "time_calc",
        "role": "duration_minutes",
        "label": "Time",
        "widget": "display",
        "width": 10,
        "default": "0 min",
        "sticky": "e",
        "bold": True,
        "derived": True,
    },
]
DEFAULT_DOWNTIME_ROW_FIELDS = [
    {
        "id": "start",
        "role": "start_clock",
        "label": "Start",
        "widget": "entry",
        "width": 8,
        "math_trigger": True,
        "open_row_trigger": True,
        "user_input": True,
    },
    {
        "id": "stop",
        "role": "stop_clock",
        "label": "Stop",
        "widget": "entry",
        "width": 8,
        "math_trigger": True,
        "open_row_trigger": True,
        "user_input": True,
    },
    {
        "id": "code",
        "role": "downtime_code",
        "label": "Code",
        "widget": "combobox",
        "width": 18,
        "state": "readonly",
        "options_source": "downtime_codes",
        "open_row_trigger": True,
        "user_input": True,
    },
    {
        "id": "cause",
        "role": "cause_text",
        "label": "Cause",
        "widget": "entry",
        "width": 24,
        "expand": True,
        "sticky": "ew",
        "open_row_trigger": True,
        "user_input": True,
    },
    {
        "id": "time_calc",
        "role": "duration_minutes",
        "label": "Time",
        "widget": "display",
        "width": 10,
        "default": "0 min",
        "sticky": "e",
        "bold": True,
        "bootstyle": "danger",
        "derived": True,
    },
]
IMPLEMENTED_BEHAVIOR_PROFILES = ("header", "production", "downtime")
SAFE_EXPRESSION_EVALUATOR = SafeExpressionEvaluator()


class DataHandlerService:
    def __init__(self, form_id=None, data_registry=None):
        self.data_registry = data_registry or ExternalDataRegistry()
        self.form_registry = FormDefinitionRegistry()
        self.form_registry.ensure_legacy_forms_migrated()
        self.form_info = self.form_registry.get_form(form_id) if form_id else self.form_registry.get_active_form()
        if isinstance(self.form_info, dict) and self.form_info.get("load_path") and os.path.exists(self.form_info["load_path"]):
            self.config_path = self.form_info["load_path"]
            with open(self.config_path, "r", encoding="utf-8") as handle:
                self.config = self._normalize_layout_config(json.load(handle))
        else:
            self.config_path = None
            self.config = self._normalize_layout_config({})
        self.header_section_id = self._resolve_section_id_by_profile("header", fallback="header")
        self.production_section_id = self._resolve_section_id_by_profile("production", fallback="production")
        self.downtime_section_id = self._resolve_section_id_by_profile("downtime", fallback="downtime")
        self.settings = self.load_settings()
        self.pending_dir = ensure_external_data_directory("pending")
        self._operation_warnings = []

    def _resolve_section_id_by_profile(self, behavior_profile, fallback=""):
        declared_sections = self.config.get("sections", [])
        for section in declared_sections:
            if not isinstance(section, dict):
                continue
            if str(section.get("behavior_profile") or section.get("id") or "").strip().lower() == behavior_profile.strip().lower():
                return str(section.get("id") or "").strip().lower()
        return str(fallback or behavior_profile).strip().lower()

    def _is_routed_section_name(self, section_name, routed_section_id, legacy_section_name):
        normalized = str(section_name or "").strip().lower()
        return bool(normalized and (normalized == str(routed_section_id or "").strip().lower() or normalized == str(legacy_section_name or "").strip().lower()))

    def _normalize_layout_config(self, config):
        normalized = dict(config) if isinstance(config, dict) else {}
        normalized["sections"] = self._normalize_sections(normalized)
        normalized["header_fields"] = self._normalize_header_field_configs(normalized.get("header_fields"))
        if "export_prefix" in normalized:
            normalized["export_prefix"] = str(normalized["export_prefix"] if normalized["export_prefix"] is not None else "").strip()
        else:
            form_name = (self.form_info.get("name") or self.form_info.get("id") or "Form") if isinstance(self.form_info, dict) else "Form"
            normalized["export_prefix"] = str(form_name).strip()

        for section in normalized["sections"]:
            fields_key = str(section.get("fields_key") or "").strip()
            if not fields_key:
                continue
            section_type = str(section.get("section_type") or "single").strip().lower()
            behavior_profile = str(section.get("behavior_profile") or section.get("id") or "").strip().lower()
            if section_type == "single":
                if fields_key == "header_fields":
                    normalized[fields_key] = self._normalize_header_field_configs(normalized.get(fields_key))
                else:
                    normalized[fields_key] = self._normalize_generic_field_configs(normalized.get(fields_key))
                continue
            normalized[fields_key] = self._normalize_row_field_configs(normalized.get(fields_key), behavior_profile)
        return normalized

    def _normalize_sections(self, config):
        raw_sections = config.get("sections") if isinstance(config, dict) else None
        if not isinstance(raw_sections, list):
            raw_sections = []

        normalized_sections = []
        seen_ids = set()

        for raw_section in raw_sections:
            if not isinstance(raw_section, dict):
                continue
            section_id = str(raw_section.get("id", "")).strip().lower()
            if not section_id or section_id in seen_ids:
                continue
            normalized_section = dict(raw_section)
            normalized_section["id"] = section_id
            normalized_section["name"] = str(
                raw_section.get("name", normalized_section.get("name", section_id.replace("_", " ").title()))
            ).strip() or section_id.replace("_", " ").title()

            description_text = str(raw_section.get("description", normalized_section.get("description", ""))).strip()
            if description_text:
                normalized_section["description"] = description_text
            else:
                normalized_section.pop("description", None)

            fields_key = str(raw_section.get("fields_key", normalized_section.get("fields_key", ""))).strip()
            if fields_key:
                normalized_section["fields_key"] = fields_key
            else:
                normalized_section.pop("fields_key", None)

            mapping_key = str(raw_section.get("mapping_key", normalized_section.get("mapping_key", ""))).strip()
            if mapping_key:
                normalized_section["mapping_key"] = mapping_key
            else:
                normalized_section.pop("mapping_key", None)

            section_type = str(raw_section.get("section_type", normalized_section.get("section_type", "single"))).strip().lower()
            normalized_section["section_type"] = section_type or "single"

            behavior_profile = str(raw_section.get("behavior_profile", normalized_section.get("behavior_profile", section_id))).strip().lower()
            if behavior_profile:
                normalized_section["behavior_profile"] = behavior_profile
            else:
                normalized_section.pop("behavior_profile", None)

            if normalized_section["section_type"] == "repeating":
                default_max_rows = raw_section.get("default_max_rows", normalized_section.get("default_max_rows"))
                if default_max_rows not in (None, ""):
                    try:
                        normalized_section["default_max_rows"] = max(1, int(default_max_rows))
                    except (TypeError, ValueError):
                        normalized_section["default_max_rows"] = default_max_rows
                else:
                    normalized_section.pop("default_max_rows", None)
            else:
                normalized_section.pop("default_max_rows", None)

            normalized_sections.append(normalized_section)
            seen_ids.add(section_id)

        return normalized_sections

    def _normalize_bool_setting(self, value, default=False):
        if isinstance(value, bool):
            return value
        normalized = str(value or "").strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
        return bool(default)

    def _normalize_header_field_configs(self, configured_fields):
        if not isinstance(configured_fields, list):
            return []

        normalized_fields = []
        seen_ids = set()
        for field in configured_fields:
            if not isinstance(field, dict):
                continue
            field_id = str(field.get("id", "")).strip()
            if not field_id or field_id in seen_ids:
                continue
            normalized_field = dict(field)
            role_name = resolve_header_field_role(field_id, normalized_field.get("role"))
            if role_name:
                normalized_field["role"] = role_name
            else:
                normalized_field.pop("role", None)
            normalized_field["import_enabled"] = self._normalize_bool_setting(normalized_field.get("import_enabled"), default=True)
            normalized_field["export_enabled"] = self._normalize_bool_setting(normalized_field.get("export_enabled"), default=True)
            normalized_fields.append(normalized_field)
            seen_ids.add(field_id)
        return normalized_fields

    def _normalize_generic_field_configs(self, configured_fields):
        if not isinstance(configured_fields, list):
            return []

        normalized_fields = []
        seen_ids = set()
        for field in configured_fields:
            if not isinstance(field, dict):
                continue
            field_id = str(field.get("id", "")).strip()
            if not field_id or field_id in seen_ids:
                continue
            normalized_fields.append(dict(field))
            seen_ids.add(field_id)
        return normalized_fields

    def _normalize_row_field_configs(self, configured_fields, section_name):
        if not isinstance(configured_fields, list):
            return []

        normalized_fields = []
        seen_ids = set()
        for field in configured_fields:
            if not isinstance(field, dict):
                continue
            field_id = str(field.get("id", "")).strip()
            if not field_id or field_id in seen_ids:
                continue
            normalized_field = dict(field)
            role_name = resolve_row_field_role(section_name, field_id, normalized_field.get("role"))
            if role_name:
                normalized_field["role"] = role_name
            else:
                normalized_field.pop("role", None)
            normalized_fields.append(normalized_field)
            seen_ids.add(field_id)
        return normalized_fields

    def load_settings(self):
        default_settings = {
            "export_directory": os.path.join("data", "exports"),
            "organize_exports_by_date": True,
        }
        settings = self.data_registry.load_json("settings", default_factory=lambda: dict(default_settings))
        if not isinstance(settings, dict):
            settings = dict(default_settings)
        return settings

    def parse_export_date(self, raw_date):
        date_text = str(raw_date or "").strip()
        if not date_text:
            return None
        for fmt in ("%m/%d/%Y", "%m-%d-%Y", "%m%d%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(date_text, fmt)
            except ValueError:
                continue
        return None

    def format_cell_value(self, value):
        if value is None:
            return ""
        if isinstance(value, datetime):
            return value.strftime("%m/%d/%Y")
        if isinstance(value, date):
            return value.strftime("%m/%d/%Y")
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        if isinstance(value, int):
            return str(value)
        return value

    def format_header_value(self, field_id, value, number_format=None):
        formatted = self.format_cell_value(value)
        if isinstance(value, (int, float)) and number_format and "%" in str(number_format):
            return f"{value * 100:.0f}%"
        if self.get_header_field_role(field_id) == "cast_date":
            text = str(formatted or "").strip()
            if not text:
                return ""
            digits = "".join(ch for ch in text if ch.isdigit())
            if digits:
                return digits.zfill(3)[-3:]
        return formatted

    def get_header_fields(self):
        return self.get_section_field_configs(self.header_section_id)

    def get_sections(self, config=None):
        config_data = config if isinstance(config, dict) else self.config
        return [dict(section) for section in config_data.get("sections", []) if isinstance(section, dict)]

    def is_behavior_profile_implemented(self, behavior_profile):
        normalized_profile = str(behavior_profile or "").strip().lower()
        if not normalized_profile:
            return False
        return True

    def get_declared_sections(self, config=None, expected_type=None):
        sections = []
        for section in self.get_sections(config=config):
            if expected_type and str(section.get("section_type", "")).strip().lower() != expected_type:
                continue
            sections.append(section)
        return sections

    def clear_operation_warnings(self):
        self._operation_warnings = []

    def get_last_operation_warnings(self):
        return [dict(warning) for warning in self._operation_warnings]

    def format_operation_warnings(self, warnings=None):
        warning_items = warnings if warnings is not None else self._operation_warnings
        lines = []
        for warning in warning_items:
            message = str(warning.get("message") or "").strip()
            if message:
                lines.append(message)
        return "\n".join(lines)

    def collect_unsupported_profile_warnings(self, operation_name):
        seen_keys = {
            (warning.get("operation"), warning.get("section_id"), warning.get("behavior_profile"))
            for warning in self._operation_warnings
        }
        for section in self.get_declared_sections():
            behavior_profile = str(section.get("behavior_profile") or section.get("id") or "").strip().lower()
            if self.is_behavior_profile_implemented(behavior_profile):
                continue
            warning_key = (operation_name, section.get("id"), behavior_profile)
            if warning_key in seen_keys:
                continue
            section_name = str(section.get("name") or section.get("id") or behavior_profile or "Unnamed Section").strip()
            profile_label = behavior_profile or "unknown"
            self._operation_warnings.append(
                {
                    "operation": operation_name,
                    "kind": "unsupported_profile",
                    "section_id": str(section.get("id") or "").strip(),
                    "section_name": section_name,
                    "section_type": str(section.get("section_type") or "").strip().lower(),
                    "behavior_profile": profile_label,
                    "message": f"{operation_name.title()} skipped section '{section_name}' because behavior profile '{profile_label}' is not implemented yet.",
                }
            )
            seen_keys.add(warning_key)

    def get_routed_section(self, behavior_profile, config=None, expected_type=None):
        normalized_key = str(behavior_profile or "").strip().lower()
        if not normalized_key:
            return {}

        declared_sections = self.get_declared_sections(config=config, expected_type=expected_type)

        id_matches = [
            section
            for section in declared_sections
            if str(section.get("id") or "").strip().lower() == normalized_key
        ]
        if len(id_matches) == 1:
            return id_matches[0]
        if len(id_matches) > 1:
            return {}

        matching_sections = [
            section
            for section in declared_sections
            if str(section.get("behavior_profile") or "").strip().lower() == normalized_key
        ]

        if len(matching_sections) != 1:
            return {}
        return matching_sections[0]

    def get_header_field_config(self, field_id):
        for field in self.get_header_fields():
            if field.get("id") == field_id:
                return field
        return {}

    def get_header_field_role(self, field_id):
        field_config = self.get_header_field_config(field_id)
        return resolve_header_field_role(field_id, field_config.get("role"))

    def get_header_field_id_by_role(self, role_name, fallback_id=None):
        normalized_role = normalize_role_name(role_name)
        for field in self.get_header_fields():
            if resolve_header_field_role(field.get("id"), field.get("role")) == normalized_role:
                return field.get("id")
        return fallback_id

    def get_header_value_by_role(self, header_data, role_name, fallback_id=None, default=""):
        if not isinstance(header_data, dict):
            return default
        field_id = self.get_header_field_id_by_role(role_name, fallback_id=fallback_id)
        if field_id and field_id in header_data:
            return header_data.get(field_id, default)
        if fallback_id and fallback_id in header_data:
            return header_data.get(fallback_id, default)
        return default

    def get_header_field_ids(self):
        return [field.get("id") for field in self.get_header_fields() if field.get("id")]

    def get_section_field_configs(self, section_name):
        normalized_section_name = str(section_name or "").strip().lower()
        expected_type = None
        if normalized_section_name == self.header_section_id:
            expected_type = "single"
        section_config = self.get_routed_section(normalized_section_name, expected_type=expected_type)
        field_key = section_config.get("fields_key")
        if not field_key:
            return []
        fields = self.config.get(field_key, [])
        return [dict(field) for field in fields if isinstance(field, dict) and field.get("id")]

    def get_routed_repeating_section_profiles(self):
        routed_section_ids = []
        seen_section_ids = set()
        for section in self.get_declared_sections(expected_type="repeating"):
            section_id = str(section.get("id") or "").strip().lower()
            if not section_id or section_id in seen_section_ids:
                continue
            if self.get_routed_section(section_id, expected_type="repeating"):
                routed_section_ids.append(section_id)
                seen_section_ids.add(section_id)
        return routed_section_ids

    def get_section_field_role(self, section_name, field_id):
        for field in self.get_section_field_configs(section_name):
            if field.get("id") == field_id:
                return resolve_row_field_role(section_name, field_id, field.get("role"))
        return resolve_row_field_role(section_name, field_id)

    def get_section_field_id_by_role(self, section_name, role_name, fallback_id=None):
        normalized_role = normalize_role_name(role_name)
        for field in self.get_section_field_configs(section_name):
            if resolve_row_field_role(section_name, field.get("id"), field.get("role")) == normalized_role:
                return field.get("id")
        return fallback_id

    def get_row_value_by_role(self, section_name, row_data, role_name, fallback_id=None, default=None):
        if not isinstance(row_data, dict):
            return default
        field_id = self.get_section_field_id_by_role(section_name, role_name, fallback_id=fallback_id)
        if field_id and field_id in row_data:
            return row_data.get(field_id, default)
        if fallback_id and fallback_id in row_data:
            return row_data.get(fallback_id, default)
        return default

    def get_section_field_config(self, section_name, field_id):
        for field in self.get_section_field_configs(section_name):
            if field.get("id") == field_id:
                return field
        return {}

    def get_open_row_field_ids(self, section_name):
        return [field.get("id") for field in self.get_section_field_configs(section_name) if field.get("open_row_trigger")]

    def format_numeric_text(self, value, allow_decimal=False):
        text = str(value or "").strip()
        if not text:
            return ""
        try:
            numeric_value = float(text)
        except Exception:
            return text
        if numeric_value.is_integer():
            return str(int(numeric_value))
        if allow_decimal:
            return f"{numeric_value:.2f}".rstrip("0").rstrip(".")
        return str(int(round(numeric_value)))

    def normalize_date_text(self, value):
        text = str(value or "").strip()
        if not text:
            return ""
        parsed = self.parse_export_date(text)
        if parsed is None:
            return text
        return parsed.strftime("%m/%d/%Y")

    def load_form_shift_config(self):
        if isinstance(self.form_info, dict):
            shift_path = self.form_info.get("shift_config_path")
            if shift_path and os.path.exists(shift_path):
                try:
                    with open(shift_path, "r", encoding="utf-8") as handle:
                        payload = json.load(handle)
                    if isinstance(payload, dict):
                        return payload
                except Exception:
                    pass
        return {}

    def _normalize_calculation_settings(self, calculation_settings=None):
        settings = dict(DEFAULT_SHIFT_TIME_SETTINGS)
        shift_cfg = self.load_form_shift_config()
        if shift_cfg:
            settings.update(shift_cfg)
        if isinstance(calculation_settings, dict):
            settings.update(calculation_settings)
        return settings

    def _round_minutes_value(self, value, rounding_mode):
        try:
            normalized_value = float(value)
        except Exception:
            return 0
        if normalized_value <= 0:
            return 0
        normalized_mode = str(rounding_mode or "nearest").strip().lower()
        if normalized_mode == "ceil":
            return int(math.ceil(normalized_value))
        if normalized_mode == "floor":
            return int(math.floor(normalized_value))
        return int(round(normalized_value))

    def _parse_compact_time(self, value):
        digits = "".join(ch for ch in str(value or "").strip() if ch.isdigit())
        if not digits:
            return None
        digits = digits.zfill(4)[-4:]
        hours = int(digits[:2])
        minutes = int(digits[2:])
        if hours > 23 or minutes > 59:
            return None
        return (hours * 60) + minutes

    def _format_compact_time(self, total_minutes):
        normalized_minutes = int(total_minutes) % (24 * 60)
        hours, minutes = divmod(normalized_minutes, 60)
        return f"{hours:02d}{minutes:02d}"

    def _normalize_clock_formula_result(self, value):
        if value in (None, ""):
            return ""
        if isinstance(value, (int, float)):
            return self._format_compact_time(int(value))
        parsed = self._parse_compact_time(value)
        if parsed is not None:
            return self._format_compact_time(parsed)
        return str(value).strip()

    def _normalize_shift_key(self, shift_value):
        normalized = str(shift_value or "").strip()
        return normalized if normalized in {"1", "2", "3"} else ""

    def compute_shift_window(self, shift_value, raw_hours, calculation_settings=None):
        settings = self._normalize_calculation_settings(calculation_settings)
        shift_key = self._normalize_shift_key(shift_value)
        if not shift_key:
            return {"start_time": "", "end_time": "", "target_time": ""}

        total_minutes = self.calculate_shift_total_minutes(raw_hours, calculation_settings=calculation_settings)
        if total_minutes <= 0:
            return {"start_time": "", "end_time": "", "target_time": ""}

        anchor_mode = str(settings.get(f"shift_{shift_key}_anchor_mode", "start") or "start").strip().lower()
        anchor_minutes = self._parse_compact_time(settings.get(f"shift_{shift_key}_reference_time", ""))
        if anchor_minutes is None:
            return {"start_time": "", "end_time": "", "target_time": ""}

        if anchor_mode == "end":
            end_minutes = anchor_minutes
            start_minutes = end_minutes - total_minutes
        elif anchor_mode == "midpoint":
            midpoint_offset = total_minutes / 2.0
            start_minutes = int(round(anchor_minutes - midpoint_offset))
            end_minutes = start_minutes + total_minutes
        else:
            start_minutes = anchor_minutes
            end_minutes = start_minutes + total_minutes

        formulas = settings.get("formulas", {}) if isinstance(settings, dict) else {}
        formula_context = {
            "shift_anchor_mode": anchor_mode,
            "anchor_minutes": anchor_minutes,
            "shift_total_minutes": total_minutes,
            "default_start_minutes": start_minutes,
            "default_end_minutes": end_minutes,
            "day_minutes": 24 * 60,
        }
        start_formula = str(formulas.get("shift_start_time") or "").strip()
        end_formula = str(formulas.get("shift_end_time") or "").strip()
        start_time = self._normalize_clock_formula_result(
            self.evaluate_expression_formula(start_formula, formula_context, default=self._format_compact_time(start_minutes))
        )
        end_time = self._normalize_clock_formula_result(
            self.evaluate_expression_formula(end_formula, formula_context, default=self._format_compact_time(end_minutes))
        )

        target_time_field_id = self.get_header_field_id_by_role("target_time", fallback_id="target_time")
        field_cfg = self.get_header_field_config(target_time_field_id)
        suffix = field_cfg.get("suffix", " min")
        return {
            "start_time": start_time,
            "end_time": end_time,
            "target_time": f"{total_minutes}{suffix}",
        }

    def compute_target_time(self, raw_hours, calculation_settings=None):
        total_minutes = self.calculate_shift_total_minutes(raw_hours, calculation_settings=calculation_settings)
        target_time_field_id = self.get_header_field_id_by_role("target_time", fallback_id="target_time")
        field_cfg = self.get_header_field_config(target_time_field_id)
        suffix = field_cfg.get("suffix", " min")
        return f"{total_minutes}{suffix}" if total_minutes > 0 else ""

    def calculate_shift_total_minutes(self, raw_hours, calculation_settings=None):
        settings = self._normalize_calculation_settings(calculation_settings)
        try:
            hours_value = float(raw_hours or 0)
        except Exception:
            return 0

        formulas = settings.get("formulas", {}) if isinstance(settings, dict) else {}
        formula_text = str(formulas.get("shift_total_minutes") or "").strip()
        if formula_text:
            result = self.evaluate_expression_formula(
                formula_text,
                {
                    "hours": hours_value,
                    "shift_total_rounding": settings.get("shift_total_rounding", "nearest"),
                },
                default=0,
            )
            try:
                return max(0, int(float(result or 0)))
            except Exception:
                return 0
        return self._round_minutes_value(hours_value * 60, settings.get("shift_total_rounding", "nearest"))

    def normalize_target_time_text(self, value):
        total_minutes = self.parse_total_minutes(value)
        if total_minutes is None or total_minutes <= 0:
            return ""
        target_time_field_id = self.get_header_field_id_by_role("target_time", fallback_id="target_time")
        field_cfg = self.get_header_field_config(target_time_field_id)
        suffix = field_cfg.get("suffix", " min")
        return f"{total_minutes}{suffix}"

    def normalize_header_field_value(self, field_id, value, header_data=None, calculation_settings=None):
        header_data = header_data or {}
        text = str(value or "").strip()
        field_role = self.get_header_field_role(field_id)
        date_field_id = self.get_header_field_id_by_role("log_date", fallback_id="date")
        shift_field_id = self.get_header_field_id_by_role("shift_number", fallback_id="shift")
        hours_field_id = self.get_header_field_id_by_role("shift_hours", fallback_id="hours")
        override_field_id = self.get_header_field_id_by_role("header_override_toggle", fallback_id="header_override")
        is_override = str(header_data.get(override_field_id, "")).strip().lower() in ("true", "1", "yes", "on")

        if field_role == "header_override_toggle":
            return "True" if is_override else "False"
        if field_role == "log_date":
            return self.normalize_date_text(text)
        if field_role == "shift_hours":
            return self.format_numeric_text(text, allow_decimal=True)
        if field_role in {"shift_number", "goal_rate", "ret_south", "ret_north", "total_molds"}:
            return self.format_numeric_text(text, allow_decimal=False)
        if field_role == "cast_date":
            if is_override and text:
                return self.format_header_value(field_id, text)
            computed = self.compute_cast_date(header_data.get(date_field_id))
            return computed or self.format_header_value(field_id, text)
        if field_role in {"shift_start_time", "shift_end_time"}:
            if is_override and text:
                return self._normalize_clock_formula_result(text)
            shift_window = self.compute_shift_window(
                header_data.get(shift_field_id),
                header_data.get(hours_field_id),
                calculation_settings=calculation_settings,
            )
            result_key = "start_time" if field_role == "shift_start_time" else "end_time"
            return shift_window.get(result_key, "")
        if field_role == "target_time":
            if is_override and text:
                return self.normalize_target_time_text(text)
            computed = self.compute_target_time(header_data.get(hours_field_id), calculation_settings=calculation_settings)
            return computed or self.normalize_target_time_text(text)
        return text

    def normalize_header_data(self, header_data, calculation_settings=None):
        normalized = {}
        raw_header = {field_id: str(header_data.get(field_id, "") or "").strip() for field_id in self.get_header_field_ids()}
        
        override_field_id = self.get_header_field_id_by_role("header_override_toggle", fallback_id="header_override")
        if override_field_id in raw_header:
            normalized[override_field_id] = self.normalize_header_field_value(
                override_field_id,
                raw_header.get(override_field_id, ""),
                raw_header,
                calculation_settings=calculation_settings,
            )

        for field_id in self.get_header_field_ids():
            if field_id == override_field_id:
                continue
            if self.get_header_field_role(field_id) in HEADER_DERIVED_ROLES:
                continue
            normalized[field_id] = self.normalize_header_field_value(
                field_id,
                raw_header.get(field_id, ""),
                {**raw_header, **normalized},
                calculation_settings=calculation_settings,
            )
        cast_date_field_id = self.get_header_field_id_by_role("cast_date", fallback_id="cast_date")
        if cast_date_field_id in raw_header:
            normalized[cast_date_field_id] = self.normalize_header_field_value(
                cast_date_field_id,
                raw_header.get(cast_date_field_id, ""),
                {**raw_header, **normalized},
                calculation_settings=calculation_settings,
            )
        for derived_role in ("shift_start_time", "shift_end_time", "target_time"):
            derived_field_id = self.get_header_field_id_by_role(derived_role)
            if derived_field_id not in raw_header:
                continue
            normalized[derived_field_id] = self.normalize_header_field_value(
                derived_field_id,
                raw_header.get(derived_field_id, ""),
                {**raw_header, **normalized},
                calculation_settings=calculation_settings,
            )
        return normalized

    def compute_cast_date(self, raw_date):
        parsed = self.parse_export_date(raw_date)
        if parsed is None:
            return ""
        return f"{parsed.timetuple().tm_yday:03}"

    def evaluate_formula_cell(self, workbook, worksheet, formula, cache=None):
        if not isinstance(formula, str) or not formula.startswith("="):
            return formula
        cache = cache if cache is not None else {}
        cache_key = (worksheet.title, formula)
        if cache_key in cache:
            return cache[cache_key]
        expression = formula[1:].strip()

        def resolve_reference(token):
            if "!" in token:
                sheet_name, cell_ref = token.split("!", 1)
                sheet_name = sheet_name.strip("'")
                target_ws = workbook[sheet_name]
            else:
                cell_ref = token
                target_ws = worksheet
            return self.resolve_import_cell_value(workbook, target_ws, cell_ref, cache)

        def replace_sum(match):
            args = [part.strip() for part in match.group(1).split(",") if part.strip()]
            total = 0
            for arg in args:
                if ":" in arg:
                    if "!" in arg:
                        sheet_name, cell_range = arg.split("!", 1)
                        target_ws = workbook[sheet_name.strip("'")]
                    else:
                        cell_range = arg
                        target_ws = worksheet
                    for row in target_ws[cell_range]:
                        for cell in row:
                            value = self.resolve_import_cell_value(workbook, target_ws, cell.coordinate, cache)
                            if isinstance(value, (int, float)):
                                total += value
                            elif value not in (None, ""):
                                try:
                                    total += float(value)
                                except Exception:
                                    pass
                else:
                    value = resolve_reference(arg)
                    if isinstance(value, (int, float)):
                        total += value
                    elif value not in (None, ""):
                        try:
                            total += float(value)
                        except Exception:
                            pass
            return str(total)

        expression = re.sub(r"SUM\(([^\)]*)\)", replace_sum, expression, flags=re.IGNORECASE)
        ref_pattern = re.compile(r"(?<![A-Z0-9_'])((?:'[^']+'!)?[A-Z]+\d+)")

        def replace_ref(match):
            token = match.group(1)
            value = resolve_reference(token)
            if value in (None, ""):
                return "0"
            if isinstance(value, str):
                try:
                    return str(float(value))
                except Exception:
                    return "0"
            return str(value)

        expression = ref_pattern.sub(replace_ref, expression)
        result = self._evaluate_safe_expression(expression, default=None)
        cache[cache_key] = result
        return result

    def resolve_import_cell_value(self, workbook, worksheet, cell_ref, cache=None):
        cache = cache if cache is not None else {}
        cell = worksheet[cell_ref]
        value = cell.value
        if isinstance(value, str) and value.startswith("="):
            return self.evaluate_formula_cell(workbook, worksheet, value, cache)
        return value

    def normalize_time_value(self, value):
        if value is None:
            return ""
        text = str(value).strip()
        if not text:
            return ""
        digits = "".join(ch for ch in text if ch.isdigit())
        if not digits:
            return ""
        return digits.zfill(4)[-4:]

    def parse_total_minutes(self, value):
        if value is None:
            return None
        if isinstance(value, (int, float)):
            return max(0, int(value))
        text = str(value).strip()
        if not text:
            return None
        digits = "".join(ch for ch in text if ch.isdigit())
        if not digits:
            return None
        return max(0, int(digits))

    def calculate_duration_minutes(self, start_value, stop_value, allow_overnight=True):
        start_text = self.normalize_time_value(start_value)
        stop_text = self.normalize_time_value(stop_value)
        if len(start_text) != 4 or len(stop_text) != 4:
            return None
        start_minutes = int(start_text[:2]) * 60 + int(start_text[2:])
        stop_minutes = int(stop_text[:2]) * 60 + int(stop_text[2:])
        if stop_minutes < start_minutes:
            if not allow_overnight:
                return None
            stop_minutes += 24 * 60
        return stop_minutes - start_minutes

    def calculate_runtime_downtime_minutes(self, start_value, stop_value, calculation_settings=None, fallback_label=None):
        settings = self._normalize_calculation_settings(calculation_settings)
        start_text = self.normalize_time_value(start_value)
        stop_text = self.normalize_time_value(stop_value)
        if len(start_text) != 4 or len(stop_text) != 4:
            if fallback_label is not None:
                return self.parse_total_minutes(fallback_label)
            return None

        start_minutes = int(start_text[:2]) * 60 + int(start_text[2:])
        stop_minutes = int(stop_text[:2]) * 60 + int(stop_text[2:])
        formulas = settings.get("formulas", {}) if isinstance(settings, dict) else {}
        formula_text = str(formulas.get("downtime_minutes") or "").strip()
        if formula_text:
            result = self.evaluate_expression_formula(
                formula_text,
                {
                    "start_minutes": start_minutes,
                    "stop_minutes": stop_minutes,
                    "allow_overnight_downtime": bool(settings.get("allow_overnight_downtime", True)),
                    "day_minutes": 24 * 60,
                    "invalid_value": -1,
                },
                default=-1,
            )
            try:
                normalized = int(float(result))
            except Exception:
                normalized = -1
            if normalized >= 0:
                return normalized
            if fallback_label is not None:
                return self.parse_total_minutes(fallback_label)
            return None

        return self.calculate_duration_minutes(
            start_value,
            stop_value,
            allow_overnight=bool(settings.get("allow_overnight_downtime", True)),
        )

    def calculate_stop_time(self, start_value, total_minutes_value, calculation_settings=None):
        settings = self._normalize_calculation_settings(calculation_settings)
        start_text = self.normalize_time_value(start_value)
        total_minutes = self.parse_total_minutes(total_minutes_value)
        if len(start_text) != 4 or total_minutes is None:
            return ""
        start_minutes = int(start_text[:2]) * 60 + int(start_text[2:])
        stop_minutes = (start_minutes + total_minutes) % (24 * 60)

        formulas = settings.get("formulas", {}) if isinstance(settings, dict) else {}
        formula_text = str(formulas.get("downtime_stop_clock") or "").strip()
        if formula_text:
            result = self.evaluate_expression_formula(
                formula_text,
                {
                    "start_minutes": start_minutes,
                    "duration_minutes": total_minutes,
                    "default_stop_minutes": stop_minutes,
                    "day_minutes": 24 * 60,
                },
                default=self._format_compact_time(stop_minutes),
            )
            return self._normalize_clock_formula_result(result)

        return self._format_compact_time(stop_minutes)

    def get_export_directory(self, raw_date):
        default_export_directory = os.path.join("data", "exports")
        base_dir = str(self.settings.get("export_directory", default_export_directory) or default_export_directory).strip() or default_export_directory
        target_dir = base_dir if os.path.isabs(base_dir) else external_path(base_dir)
        if self.settings.get("organize_exports_by_date", True):
            export_date = self.parse_export_date(raw_date)
            if export_date is not None:
                year_dir = os.path.join(target_dir, export_date.strftime("%Y"))
                legacy_month_dir = os.path.join(year_dir, export_date.strftime("%m"))
                month_folder = export_date.strftime("%m %B")
                target_dir = os.path.join(year_dir, month_folder)
                if os.path.isdir(legacy_month_dir) and not os.path.exists(target_dir):
                    os.makedirs(year_dir, exist_ok=True)
                    os.rename(legacy_month_dir, target_dir)
        os.makedirs(target_dir, exist_ok=True)
        return target_dir

    def _evaluate_safe_expression(self, expression, names=None, functions=None, default=None):
        try:
            return SAFE_EXPRESSION_EVALUATOR.evaluate(expression, names=names, functions=functions)
        except Exception:
            return default

    def _build_formula_functions(self):
        def if_value(condition, true_value, false_value):
            return true_value if condition else false_value

        def float_value(value, fallback=0.0):
            try:
                return float(value)
            except Exception:
                return fallback

        def int_value(value, fallback=0):
            try:
                return int(float(value))
            except Exception:
                return fallback

        def format_clock(value, fallback=""):
            normalized = self._normalize_clock_formula_result(value)
            if normalized:
                return normalized
            return self._normalize_clock_formula_result(fallback)

        return {
            "if_value": if_value,
            "round_minutes": self._round_minutes_value,
            "max_value": max,
            "min_value": min,
            "abs_value": abs,
            "float_value": float_value,
            "int_value": int_value,
            "format_clock": format_clock,
        }

    def calculate_formula(self, formula_str, data_context):
        expression = str(formula_str or "")
        for key, value in (data_context or {}).items():
            placeholder = "{" + key + "}"
            if placeholder in expression:
                normalized_value = value if value not in (None, "") else "0"
                expression = expression.replace(placeholder, str(normalized_value))
        return self._evaluate_safe_expression(expression, default=0)

    def evaluate_expression_formula(self, formula_text, data_context=None, default=None):
        expression = str(formula_text or "").strip()
        if not expression:
            return default
        safe_names = dict(data_context) if isinstance(data_context, dict) else {}
        return self._evaluate_safe_expression(
            expression,
            names=safe_names,
            functions=self._build_formula_functions(),
            default=default,
        )

    def get_production_column(self, column_map, key, fallback=None):
        value = column_map.get(key, fallback)
        text = str(value or "").strip()
        return text or None

    def normalize_header_label(self, value):
        return " ".join(str(value or "").strip().lower().split())

    def detect_production_columns(self, worksheet, configured_columns, start_row):
        resolved_columns = dict(configured_columns)
        header_row = max(1, int(start_row) - 1)
        for column_index in range(1, worksheet.max_column + 1):
            raw_value = worksheet.cell(row=header_row, column=column_index).value
            normalized = self.normalize_header_label(raw_value)
            role_name = PRODUCTION_IMPORT_LABEL_ROLES.get(normalized)
            field_id = self.get_section_field_id_by_role("production", role_name) if role_name else None
            if field_id:
                resolved_columns[field_id] = openpyxl.utils.get_column_letter(column_index)
        return resolved_columns

    def get_row_mapping_config(self, section_name):
        routed_section = self.get_routed_section(section_name, expected_type="repeating")
        mapping_key = routed_section.get("mapping_key")
        mapping = self.config.get(mapping_key, {}) if mapping_key else {}
        raw_columns = mapping.get("columns", {}) if isinstance(mapping, dict) else {}
        allowed_field_ids = {field.get("id") for field in self.get_section_field_configs(section_name) if field.get("id")}
        normalized_columns = {}
        if isinstance(raw_columns, dict):
            for field_id, raw_value in raw_columns.items():
                if field_id not in allowed_field_ids:
                    continue
                normalized = self.normalize_row_mapping_column(section_name, field_id, raw_value)
                if normalized.get("column"):
                    normalized_columns[field_id] = normalized
        default_max_rows = routed_section.get("default_max_rows", DEFAULT_REPEATING_SECTION_MAX_ROWS)
        try:
            max_rows = max(1, int(mapping.get("max_rows", default_max_rows) or 1))
        except (TypeError, ValueError):
            max_rows = max(1, int(default_max_rows or DEFAULT_REPEATING_SECTION_MAX_ROWS))
        return {
            "start_row": max(1, int(mapping.get("start_row", 1) or 1)),
            "max_rows": max_rows,
            "columns": normalized_columns,
        }

    def normalize_row_mapping_column(self, section_name, field_id, raw_value):
        default_export_transform = self.get_default_row_mapping_transform(section_name, field_id, "export")
        default_import_transform = self.get_default_row_mapping_transform(section_name, field_id, "import")
        if isinstance(raw_value, dict):
            return {
                "column": str(raw_value.get("column", "")).strip(),
                "export_enabled": self._normalize_bool_setting(raw_value.get("export_enabled"), default=True),
                "import_enabled": self._normalize_bool_setting(raw_value.get("import_enabled"), default=True),
                "export_transform": str(raw_value.get("export_transform", default_export_transform) or default_export_transform).strip(),
                "import_transform": str(raw_value.get("import_transform", default_import_transform) or default_import_transform).strip(),
            }
        return {
            "column": str(raw_value or "").strip(),
            "export_enabled": True,
            "import_enabled": True,
            "export_transform": default_export_transform,
            "import_transform": default_import_transform,
        }

    def get_default_row_mapping_transform(self, section_name, field_id, direction):
        field_role = self.get_section_field_role(section_name, field_id)
        is_downtime_section = self._is_routed_section_name(section_name, self.downtime_section_id, "downtime")
        if is_downtime_section and field_role == "downtime_code":
            return "code_number" if direction == "export" else "code_lookup"
        if is_downtime_section and field_role == "stop_clock":
            return "duration_minutes" if direction == "export" else "stop_from_duration"
        return "value"

    def row_has_values(self, section_name, row_data, field_ids=None):
        candidate_fields = list(field_ids or self.get_open_row_field_ids(section_name) or row_data.keys())
        for field_id in candidate_fields:
            value = row_data.get(field_id)
            if isinstance(value, bool):
                if value:
                    return True
                continue
            if str(value or "").strip():
                return True
        return False

    def resolve_row_export_value(self, section_name, field_id, row_data, column_config, calculation_settings=None):
        value = row_data.get(field_id)
        transform = column_config.get("export_transform", "value")
        field_role = self.get_section_field_role(section_name, field_id)
        is_downtime_section = self._is_routed_section_name(section_name, self.downtime_section_id, "downtime")

        if transform == "code_number" or (is_downtime_section and field_role == "downtime_code"):
            mode = "both"
            if calculation_settings and isinstance(calculation_settings, dict):
                mode = calculation_settings.get("downtime_code_export_mode", "both")
            field_config = self.get_section_field_config(section_name, field_id)
            source_name = field_config.get("options_source", "downtime_codes")
            from app.downtime_codes import format_generic_code_for_export
            return format_generic_code_for_export(value, source_name, mode)

        if transform == "duration_minutes":
            return self.calculate_runtime_downtime_minutes(
                self.get_row_value_by_role(section_name, row_data, "start_clock", fallback_id="start"),
                self.get_row_value_by_role(section_name, row_data, "stop_clock", fallback_id="stop"),
                calculation_settings=calculation_settings,
                fallback_label=self.get_row_value_by_role(section_name, row_data, "duration_minutes", fallback_id="time_calc"),
            )
        if transform == "bool_int":
            return 1 if bool(value) else 0
        if transform == "minutes_label":
            return self.parse_total_minutes(value)
        return value

    def resolve_row_import_value(self, section_name, field_id, raw_value, partial_row, column_config, calculation_settings=None):
        transform = column_config.get("import_transform", "value")
        if transform == "code_lookup":
            field_config = self.get_section_field_config(section_name, field_id)
            source_name = field_config.get("options_source", "downtime_codes")
            from app.downtime_codes import normalize_generic_code_value
            return normalize_generic_code_value(raw_value, source_name)
        if transform == "stop_from_duration":
            return self.calculate_stop_time(
                self.get_row_value_by_role(section_name, partial_row, "start_clock", fallback_id="start"),
                raw_value,
                calculation_settings=calculation_settings,
            )

        field_config = self.get_section_field_config(section_name, field_id)
        if field_config.get("widget") == "checkbutton":
            return self._coerce_bool(raw_value)
        return self.format_cell_value(raw_value)

    def _coerce_bool(self, value):
        if isinstance(value, bool):
            return value
        text = str(value or "").strip().lower()
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off"}:
            return False
        return False

    def _resolve_export_template_path(self):
        template_path = str(self.config.get("template_path", "") or "").strip()
        if not template_path:
            return None
        if os.path.isabs(template_path) and os.path.exists(template_path):
            return template_path
        if os.path.exists(template_path):
            return os.path.abspath(template_path)
        external_candidate = external_path(template_path)
        if os.path.exists(external_candidate):
            return external_candidate
        resolved_path = local_or_resource_path(template_path)
        if os.path.exists(resolved_path):
            return resolved_path
        resolved_path = resource_path(template_path)
        if os.path.exists(resolved_path):
            return resolved_path
        return None

    def _resolve_export_sheet_name(self):
        template_block = self.config.get("template") if isinstance(self.config.get("template"), dict) else {}
        candidates = [
            template_block.get("sheet_name"),
            self.config.get("sheet_name"),
            self.config.get("form_name"),
            self.form_info.get("name") if isinstance(self.form_info, dict) else None,
            self.config.get("export_prefix"),
            "Form",
        ]
        raw_name = ""
        for candidate in candidates:
            text = str(candidate or "").strip()
            if text:
                raw_name = text
                break
        sanitized = re.sub(r"[:\\/?*\[\]]", "_", raw_name or "Form").strip() or "Form"
        return sanitized[:31]

    def get_repeating_section_ids(self):
        section_ids = []
        seen = set()
        for section in self.config.get("sections", []):
            if not isinstance(section, dict):
                continue
            if str(section.get("section_type") or "single").strip().lower() != "repeating":
                continue
            sec_id = str(section.get("id") or "").strip().lower()
            if sec_id and sec_id not in seen:
                section_ids.append(sec_id)
                seen.add(sec_id)
        return section_ids

    def _create_export_workbook(self, target_path):
        template_path = self._resolve_export_template_path()
        if not template_path and isinstance(self.form_info, dict):
            pkg_template = self.form_info.get("template_path")
            if pkg_template and os.path.exists(pkg_template):
                template_path = pkg_template
        if template_path:
            shutil.copy(template_path, target_path)
            workbook = openpyxl.load_workbook(target_path)
        else:
            workbook = openpyxl.Workbook()
            workbook.active.title = self._resolve_export_sheet_name()
        return workbook

    def export_to_template(self, ui_data, shift, date_str, calculation_settings=None, target_path_override=None):
        self.clear_operation_warnings()
        self.collect_unsupported_profile_warnings("export")
        if target_path_override:
            target_path = target_path_override
        else:
            clean_date = str(date_str or "").replace("/", "")
            form_name = self.form_info.get("name", "Form") if isinstance(self.form_info, dict) else "Form"
            export_prefix = str(self.config.get("export_prefix", form_name) or form_name).strip()
            if not export_prefix:
                export_prefix = form_name
            suffix = f"{shift}{clean_date}".strip()
            filename = f"{export_prefix} {suffix}.xlsx" if suffix else f"{export_prefix}.xlsx"
            target_path = os.path.join(self.get_export_directory(date_str), filename)
        wb = self._create_export_workbook(target_path)
        sheet_name = self._resolve_export_sheet_name()
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
        for field in self.get_header_fields():
            cell_coord = field.get("cell")
            header_payload = ui_data.get(self.header_section_id, ui_data.get("header", {}))
            val = header_payload.get(field["id"])
            if field.get("export_enabled", True) and not cell_coord:
                self._operation_warnings.append(
                    {
                        "operation": "export",
                        "kind": "missing_cell_coordinate",
                        "field_id": str(field.get("id") or ""),
                        "message": (
                            f"Header field '{field.get('id', '?')}' is marked for export but has no cell coordinate "
                            "assigned. Set the 'cell' value in the Layout Manager → Block View → Header Fields to "
                            "enable export for this field."
                        ),
                    }
                )
            if cell_coord and field.get("export_enabled", True):
                cell = ws[cell_coord]
                from openpyxl.cell.cell import MergedCell
                if isinstance(cell, MergedCell):
                    for range_ in ws.merged_cells.ranges:
                        if cell_coord in range_:
                            ws.cell(range_.min_row, range_.min_col).value = val
                            break
                else:
                    cell.value = val

        for section_name in self.get_repeating_section_ids():
            mapping = self.get_row_mapping_config(section_name)
            start_row = mapping["start_row"]
            columns = mapping["columns"]
            export_field_ids = [field_id for field_id, column_config in columns.items() if column_config.get("export_enabled")]
            export_rows = [
                row for row in ui_data.get(section_name, [])
                if self.row_has_values(section_name, row, export_field_ids)
            ]
            for index, row_data in enumerate(export_rows):
                current_row = start_row + index
                for field_id, column_config in columns.items():
                    if not column_config.get("export_enabled"):
                        continue
                    column_letter = column_config.get("column")
                    if not column_letter:
                        continue
                    ws[f"{column_letter}{current_row}"] = self.resolve_row_export_value(
                        section_name,
                        field_id,
                        row_data,
                        column_config,
                        calculation_settings=calculation_settings,
                    )
        wb.save(target_path)
        wb.close()
        return target_path

    def import_from_excel(self, file_path, calculation_settings=None):
        self.clear_operation_warnings()
        self.collect_unsupported_profile_warnings("import")
        workbook = openpyxl.load_workbook(file_path, data_only=True)
        formula_workbook = openpyxl.load_workbook(file_path, data_only=False)
        sheet_name = self._resolve_export_sheet_name()
        worksheet = workbook[sheet_name] if sheet_name in workbook.sheetnames else workbook.active
        formula_worksheet = formula_workbook[sheet_name] if sheet_name in formula_workbook.sheetnames else formula_workbook.active
        formula_cache = {}
        data = {self.header_section_id: {}}
        repeating_section_ids = self.get_repeating_section_ids()
        for section_name in repeating_section_ids:
            data[section_name] = []
        header_fields = self.get_header_fields()
        declared_header_ids = {str(f.get("id") or "").strip() for f in header_fields if isinstance(f, dict)}
        for field in header_fields:
            cell_coord = field.get("cell")
            if cell_coord and field.get("import_enabled", True):
                value = worksheet[cell_coord].value
                if value is None:
                    value = self.resolve_import_cell_value(formula_workbook, formula_worksheet, cell_coord, formula_cache)
                number_format = formula_worksheet[cell_coord].number_format if cell_coord else None
                data[self.header_section_id][field["id"]] = self.format_header_value(field["id"], value, number_format)
        cast_date_field_id = self.get_header_field_id_by_role("cast_date", fallback_id=None)
        date_field_id = self.get_header_field_id_by_role("log_date", fallback_id=None)
        if cast_date_field_id and cast_date_field_id in declared_header_ids and not data[self.header_section_id].get(cast_date_field_id):
            data[self.header_section_id][cast_date_field_id] = self.compute_cast_date(data[self.header_section_id].get(date_field_id))

        for section_name in repeating_section_ids:
            mapping = self.get_row_mapping_config(section_name)
            for index in range(mapping["max_rows"]):
                row_idx = mapping["start_row"] + index
                row_data = {}
                for field_id, column_config in mapping["columns"].items():
                    if not column_config.get("import_enabled"):
                        continue
                    column_letter = column_config.get("column")
                    if not column_letter:
                        continue
                    cell_ref = f"{column_letter}{row_idx}"
                    raw_value = worksheet[cell_ref].value
                    if raw_value is None:
                        raw_value = self.resolve_import_cell_value(formula_workbook, formula_worksheet, cell_ref, formula_cache)
                    row_data[field_id] = self.resolve_row_import_value(
                        section_name,
                        field_id,
                        raw_value,
                        row_data,
                        column_config,
                        calculation_settings=calculation_settings,
                    )

                if not self.row_has_values(section_name, row_data, mapping["columns"].keys()):
                    break
                data[section_name].append(row_data)

        workbook.close()
        formula_workbook.close()
        return data

    def import_document(self, file_path, calculation_settings=None):
        if not file_path or not os.path.exists(file_path):
            raise FileNotFoundError(f"Import file does not exist: {file_path}")
        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".txt":
            return self.import_from_text(file_path)
        elif ext == ".doc":
            return self.import_from_word(file_path)
        else:
            return self.import_from_excel(file_path, calculation_settings)

    def import_from_text(self, file_path):
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        lines = content.splitlines()
        
        data = {self.header_section_id: {}}
        for s_name in self.get_routed_repeating_section_profiles():
            data[s_name] = []
            
        header_fields = self.get_header_fields()
        label_to_id = { (f.get("label") or f.get("id")).strip().lower(): f.get("id") for f in header_fields }
        
        header_start = -1
        for idx, line in enumerate(lines):
            if line.strip() == "HEADER INFO:":
                header_start = idx
                break
        if header_start != -1:
            for idx in range(header_start + 1, len(lines)):
                line = lines[idx]
                if line.strip().startswith("-") or line.strip().startswith("=") or not line.strip() or line.strip() in ("PRODUCTION JOBS:", "DOWNTIME ISSUES:"):
                    break
                parts = line.strip().split(": ", 1)
                if len(parts) == 2:
                    lbl = parts[0].strip().lower()
                    val = parts[1].strip()
                    if lbl in label_to_id:
                        data[self.header_section_id][label_to_id[lbl]] = val
                        
        production_fields = self.get_section_field_configs(self.production_section_id)
        data[self.production_section_id] = self._parse_text_repeating_section(lines, "PRODUCTION JOBS:", production_fields)
        
        downtime_fields = self.get_section_field_configs(self.downtime_section_id)
        data[self.downtime_section_id] = self._parse_text_repeating_section(lines, "DOWNTIME ISSUES:", downtime_fields)
        
        return data

    def _parse_text_repeating_section(self, lines, section_header, fields):
        section_index = -1
        for idx, line in enumerate(lines):
            if line.strip() == section_header:
                section_index = idx
                break
        if section_index == -1:
            return []
            
        if section_index + 1 >= len(lines):
            return []
        next_line = lines[section_index + 1].strip()
        if "(no" in next_line.lower():
            return []
            
        headers_line = lines[section_index + 1]
        
        labels = [f.get("label") or f.get("id") for f in fields]
        start_indices = []
        current_pos = 2
        for label in labels:
            pos = headers_line.find(label, current_pos)
            if pos != -1:
                start_indices.append(pos)
                current_pos = pos + len(label)
            else:
                start_indices.append(current_pos)
                current_pos += len(label) + 3
                
        rows = []
        for idx in range(section_index + 3, len(lines)):
            line = lines[idx]
            if line.strip().startswith("-") or line.strip().startswith("=") or not line.strip() or line.strip() in ("HEADER INFO:", "PRODUCTION JOBS:", "DOWNTIME ISSUES:"):
                break
                
            row_data = {}
            for i, f in enumerate(fields):
                field_id = f.get("id")
                start = start_indices[i]
                end = start_indices[i+1] if i + 1 < len(start_indices) else len(line)
                val = line[start:end].strip()
                row_data[field_id] = val
            rows.append(row_data)
        return rows

    def import_from_word(self, file_path):
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                html_content = f.read()
        except UnicodeDecodeError as err:
            raise ValueError(
                "The selected file appears to be a binary Word document. "
                "Only the app-exported HTML-format Word documents (.doc) are supported. "
                "Importing binary Word files is not supported."
            ) from err
            
        parser = WordDumpParser()
        parser.feed(html_content)
        
        data = {self.header_section_id: {}}
        for s_name in self.get_routed_repeating_section_profiles():
            data[s_name] = []
            
        header_fields = self.get_header_fields()
        label_to_id = { (f.get("label") or f.get("id")).strip().lower(): f.get("id") for f in header_fields }
        
        meta_rows = parser.sections.get("meta-table") or []
        for row in meta_rows:
            for idx in range(0, len(row), 2):
                if idx + 1 < len(row):
                    lbl_cell = row[idx][1].replace('\xa0', ' ').strip()
                    val_cell = row[idx+1][1].replace('\xa0', ' ').strip()
                    if lbl_cell.endswith(":"):
                        lbl_text = lbl_cell[:-1].strip().lower()
                    else:
                        lbl_text = lbl_cell.strip().lower()
                    if lbl_text in label_to_id:
                        data[self.header_section_id][label_to_id[lbl_text]] = val_cell
                        
        production_fields = self.get_section_field_configs(self.production_section_id)
        prod_rows = parser.sections.get("production jobs") or parser.sections.get("header information")
        if not prod_rows:
            for k, v in parser.sections.items():
                if "production" in k:
                    prod_rows = v
                    break
        if prod_rows:
            data[self.production_section_id] = self._parse_html_repeating_section(prod_rows, production_fields)
            
        downtime_fields = self.get_section_field_configs(self.downtime_section_id)
        dt_rows = parser.sections.get("downtime issues")
        if not dt_rows:
            for k, v in parser.sections.items():
                if "downtime" in k:
                    dt_rows = v
                    break
        if dt_rows:
            data[self.downtime_section_id] = self._parse_html_repeating_section(dt_rows, downtime_fields)
            
        return data

    def _parse_html_repeating_section(self, rows, fields):
        if not rows:
            return []
        header_cells = [cell[1].replace('\xa0', ' ').strip().lower() for cell in rows[0]]
        label_to_id = { (f.get("label") or f.get("id")).strip().lower(): f.get("id") for f in fields }
        
        col_mapping = {}
        for col_idx, h_text in enumerate(header_cells):
            if h_text in label_to_id:
                col_mapping[col_idx] = label_to_id[h_text]
                
        parsed_rows = []
        for r_idx in range(1, len(rows)):
            row = rows[r_idx]
            row_data = {}
            for col_idx, cell in enumerate(row):
                if col_idx in col_mapping:
                    field_id = col_mapping[col_idx]
                    row_data[field_id] = cell[1].replace('\xa0', ' ').strip()
            if any(row_data.values()):
                parsed_rows.append(row_data)
        return parsed_rows


class WordDumpParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current_tag = None
        self.current_table_class = None
        self.in_table = False
        self.in_tr = False
        self.in_td = False
        self.in_th = False
        self.in_h2 = False
        self.h2_text = ""
        self.current_cell_text = []
        self.table_rows = []
        self.current_row = []
        self.sections = {}
        self.last_h2 = ""

    def handle_starttag(self, tag, attrs):
        self.current_tag = tag
        attrs_dict = dict(attrs)
        if tag == "h2":
            self.in_h2 = True
            self.h2_text = ""
        elif tag == "table":
            self.in_table = True
            self.current_table_class = attrs_dict.get("class")
            self.table_rows = []
        elif tag == "tr":
            self.in_tr = True
            self.current_row = []
        elif tag == "td":
            self.in_td = True
            self.current_cell_text = []
        elif tag == "th":
            self.in_th = True
            self.current_cell_text = []

    def handle_endtag(self, tag):
        if tag == "h2":
            self.in_h2 = False
            self.last_h2 = self.h2_text.strip().lower()
        elif tag == "td" or tag == "th":
            self.in_td = False
            self.in_th = False
            cell_content = "".join(self.current_cell_text).strip()
            self.current_row.append((tag, cell_content))
        elif tag == "tr":
            self.in_tr = False
            if self.current_row:
                self.table_rows.append(self.current_row)
        elif tag == "table":
            self.in_table = False
            section_key = self.current_table_class or self.last_h2
            self.sections[section_key] = self.table_rows

    def handle_data(self, data):
        if self.in_h2:
            self.h2_text += data
        elif self.in_td or self.in_th:
            self.current_cell_text.append(data)
