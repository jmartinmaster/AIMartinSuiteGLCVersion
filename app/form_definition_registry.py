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
from datetime import datetime
import json
import os
import re
import shutil
from copy import deepcopy

from app.external_data_registry import ExternalDataRegistry
from app.persistence import write_json_with_backup
from app.utils import ensure_external_directory, external_path, local_or_resource_path, resource_path

__module_name__ = "Form Definition Registry"
__version__ = "1.1.0"

DEFAULT_FORM_ID = "temp_form_title"
DEFAULT_FORM_NAME = "Temp Form Title"
DEFAULT_FORM_DESCRIPTION = "Default form definition backed by layout_config.json"
LEGACY_DEFAULT_FORM_IDS = {"production_logging_center"}

PACKAGE_FORM_FILENAME = "form.json"
LEGACY_PACKAGE_LAYOUT_FILENAME = "layout.json"
PACKAGE_CALCULATIONS_FILENAME = "calculations.json"
PACKAGE_SHIFT_CONFIG_FILENAME = "shift_config.json"
PACKAGE_LOOKUPS_FILENAME = "lookups.json"
PACKAGE_TEMPLATE_FILENAME = "template.xlsx"

# Process-wide caches keyed by file path & stat signature (#30, #31)
_FORM_REGISTRY_PAYLOAD_CACHE = {}
_VALIDATED_FORM_JSON_CACHE = {}


def clear_form_registry_caches():
    _FORM_REGISTRY_PAYLOAD_CACHE.clear()
    _VALIDATED_FORM_JSON_CACHE.clear()


def _file_stat_sig(path):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


class FormDefinitionRegistry:
    def __init__(self):
        self.data_registry = ExternalDataRegistry()
        self.registry_path = self.data_registry.resolve_write_path("form_definitions")
        self.forms_root_relative = os.path.join("data", "forms")
        self.forms_root = ensure_external_directory(self.forms_root_relative)
        self.registry_backup_dir = ensure_external_directory(os.path.join("data", "backups", "forms"))
        self.default_layout_relative_path = "layout_config.json"

    def _default_form_record(self):
        return {
            "id": DEFAULT_FORM_ID,
            "name": DEFAULT_FORM_NAME,
            "description": DEFAULT_FORM_DESCRIPTION,
            "layout_relative_path": self.default_layout_relative_path,
            "layout_path_mode": "local_or_resource",
            "built_in": True,
        }

    def _packaged_builtin_form_records(self):
        records = [self._default_form_record()]
        packaged_dir = resource_path(os.path.join("data", "forms"))
        if os.path.isdir(packaged_dir):
            for entry in sorted(os.listdir(packaged_dir)):
                form_id = self.canonical_form_id(entry)
                if form_id == DEFAULT_FORM_ID:
                    continue
                candidate_dir = os.path.join(packaged_dir, entry)
                form_json_path = os.path.join(candidate_dir, PACKAGE_FORM_FILENAME)
                if not os.path.isdir(candidate_dir) or not os.path.isfile(form_json_path):
                    continue
                name = form_id.replace("_", " ").title()
                description = ""
                try:
                    with open(form_json_path, "r", encoding="utf-8") as handle:
                        payload = json.load(handle)
                    if isinstance(payload, dict):
                        name = str(payload.get("form_name") or payload.get("name") or name).strip()
                        description = str(payload.get("description") or "").strip()
                except Exception:
                    pass
                records.append(
                    {
                        "id": form_id,
                        "name": name,
                        "description": description,
                        "layout_relative_path": self._build_package_file_relative_path(form_id, PACKAGE_FORM_FILENAME),
                        "layout_path_mode": "local_or_resource",
                        "built_in": True,
                    }
                )
        return records

    def _default_registry_payload(self):
        hidden_ids = set(self.get_hidden_builtin_forms())
        visible_builtins = [
            record for record in self._packaged_builtin_form_records() if record["id"] not in hidden_ids
        ]
        active_id = visible_builtins[0]["id"] if visible_builtins else None
        return {
            "schema_version": 2,
            "active_form_id": active_id,
            "forms": visible_builtins,
        }

    def normalize_form_id(self, value):
        normalized = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")
        if not normalized:
            normalized = "form"
        if normalized[0].isdigit():
            normalized = f"form_{normalized}"
        return normalized[:64]

    def canonical_form_id(self, value):
        normalized = self.normalize_form_id(value)
        if normalized in LEGACY_DEFAULT_FORM_IDS:
            return DEFAULT_FORM_ID
        return normalized

    def _build_package_dir_relative_path(self, form_id):
        return os.path.join("data", "forms", form_id).replace("\\", "/")

    def _build_package_file_relative_path(self, form_id, filename):
        return os.path.join("data", "forms", form_id, filename).replace("\\", "/")

    def _build_default_relative_path(self, form_id):
        return self._build_package_file_relative_path(form_id, PACKAGE_FORM_FILENAME)

    def _build_legacy_layout_relative_path(self, form_id):
        return self._build_package_file_relative_path(form_id, LEGACY_PACKAGE_LAYOUT_FILENAME)

    def _build_default_calculations_relative_path(self, form_id):
        return self._build_package_file_relative_path(form_id, PACKAGE_CALCULATIONS_FILENAME)

    def _build_shift_config_relative_path(self, form_id):
        return self._build_package_file_relative_path(form_id, PACKAGE_SHIFT_CONFIG_FILENAME)

    def _build_lookups_relative_path(self, form_id):
        return self._build_package_file_relative_path(form_id, PACKAGE_LOOKUPS_FILENAME)

    def _build_template_relative_path(self, form_id):
        return self._build_package_file_relative_path(form_id, PACKAGE_TEMPLATE_FILENAME)

    def get_package_paths(self, form_id):
        canonical_id = self.canonical_form_id(form_id)
        package_rel = self._build_package_dir_relative_path(canonical_id)
        form_rel = self._build_default_relative_path(canonical_id)
        legacy_layout_rel = self._build_legacy_layout_relative_path(canonical_id)
        calc_rel = self._build_default_calculations_relative_path(canonical_id)
        shift_rel = self._build_shift_config_relative_path(canonical_id)
        lookups_rel = self._build_lookups_relative_path(canonical_id)
        template_rel = self._build_template_relative_path(canonical_id)
        return {
            "package_relative_dir": package_rel,
            "package_dir": external_path(package_rel),
            "form_relative_path": form_rel,
            "form_path": external_path(form_rel),
            "legacy_layout_relative_path": legacy_layout_rel,
            "legacy_layout_path": external_path(legacy_layout_rel),
            "calculations_relative_path": calc_rel,
            "calculations_path": external_path(calc_rel),
            "shift_config_relative_path": shift_rel,
            "shift_config_path": external_path(shift_rel),
            "lookups_relative_path": lookups_rel,
            "lookups_path": external_path(lookups_rel),
            "template_relative_path": template_rel,
            "template_path": external_path(template_rel),
        }

    def _build_calculation_backup_dir(self, form_id):
        return ensure_external_directory(os.path.join("data", "backups", "form_calculations", form_id))

    def _build_default_calculation_payload(self):
        return {}

    def _read_settings_payload(self):
        settings_read_path = self.data_registry.resolve_read_path("settings")
        if not settings_read_path or not os.path.exists(settings_read_path):
            return {}
        try:
            with open(settings_read_path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
            return payload if isinstance(payload, dict) else {}
        except Exception:
            return {}

    def get_hidden_builtin_forms(self):
        payload = self._read_settings_payload()
        raw_hidden = payload.get("hidden_builtin_forms", [])
        if not isinstance(raw_hidden, list):
            return []
        normalized = []
        seen = set()
        for item in raw_hidden:
            text = str(item or "").strip()
            if not text:
                continue
            form_id = self.canonical_form_id(text)
            if form_id not in seen:
                normalized.append(form_id)
                seen.add(form_id)
        return normalized

    def _save_hidden_builtin_forms(self, hidden_ids):
        payload = self._read_settings_payload()
        normalized = []
        seen = set()
        for item in hidden_ids or []:
            text = str(item or "").strip()
            if not text:
                continue
            form_id = self.canonical_form_id(text)
            if form_id not in seen:
                normalized.append(form_id)
                seen.add(form_id)
        payload["hidden_builtin_forms"] = normalized
        settings_write_path = self.data_registry.resolve_write_path("settings")
        settings_backup_dir = self.data_registry.resolve_backup_dir("settings")
        write_json_with_backup(
            settings_write_path,
            payload,
            backup_dir=settings_backup_dir,
            keep_count=12,
        )
        return normalized

    def _ensure_calculation_metadata(self, config, form_id):
        config_data = dict(config) if isinstance(config, dict) else {}
        calculations = config_data.get("calculations") if isinstance(config_data.get("calculations"), dict) else {}
        calculation_relative_path = self._build_default_calculations_relative_path(form_id)
        calculations["companion_relative_path"] = calculation_relative_path

        sections = config_data.get("sections") if isinstance(config_data.get("sections"), list) else []
        default_profiles = []
        seen_section_ids = set()
        for section in sections:
            if not isinstance(section, dict):
                continue
            section_type = str(section.get("section_type") or "single").strip().lower()
            if section_type != "repeating":
                continue
            section_id = str(section.get("id") or "").strip().lower()
            if not section_id or section_id in seen_section_ids:
                continue
            behavior_profile = str(section.get("behavior_profile") or section_id).strip().lower()
            default_profiles.append(
                {
                    "section_id": section_id,
                    "requires_calculations": behavior_profile in {"production", "downtime"},
                    "calculation_profile": behavior_profile,
                }
            )
            seen_section_ids.add(section_id)

        raw_profiles = calculations.get("section_profiles") if isinstance(calculations.get("section_profiles"), list) else []
        normalized_profiles = []
        seen_profile_sections = set()
        for profile in raw_profiles:
            if not isinstance(profile, dict):
                continue
            section_id = str(profile.get("section_id") or "").strip().lower()
            if not section_id or section_id in seen_profile_sections:
                continue
            normalized_profiles.append(
                {
                    "section_id": section_id,
                    "requires_calculations": bool(profile.get("requires_calculations", True)),
                    "calculation_profile": str(profile.get("calculation_profile") or section_id).strip().lower(),
                }
            )
            seen_profile_sections.add(section_id)

        calculations["section_profiles"] = normalized_profiles or default_profiles
        config_data["calculations"] = calculations
        return config_data

    def _normalize_form_record(self, record, seen_ids, builtin_ids=None):
        if not isinstance(record, dict):
            return None

        raw_form_id = str(record.get("id") or "").strip()
        proposed_id = raw_form_id or record.get("name")
        form_id = self.canonical_form_id(raw_form_id) if raw_form_id else self.normalize_form_id(proposed_id)
        if form_id in seen_ids:
            return None

        known_builtins = set(builtin_ids or {DEFAULT_FORM_ID})
        name = str(record.get("name") or form_id.replace("_", " ").title()).strip()
        description = str(record.get("description") or "").strip()
        built_in = bool(record.get("built_in")) or form_id in known_builtins
        layout_relative_path = str(record.get("layout_relative_path") or "").strip().replace("\\", "/")
        layout_path_mode = str(record.get("layout_path_mode") or "external").strip().lower()

        if form_id == DEFAULT_FORM_ID:
            built_in = True
            if not layout_relative_path:
                layout_relative_path = self.default_layout_relative_path
            if layout_relative_path == self.default_layout_relative_path:
                layout_path_mode = "local_or_resource"
            elif layout_path_mode not in {"external", "local_or_resource"}:
                layout_path_mode = "external"
        elif built_in:
            if not layout_relative_path:
                layout_relative_path = self._build_default_relative_path(form_id)
            if layout_path_mode not in {"external", "local_or_resource"}:
                layout_path_mode = "local_or_resource"
        else:
            if not layout_relative_path:
                layout_relative_path = self._build_default_relative_path(form_id)
            layout_path_mode = "external"

        return {
            "id": form_id,
            "name": name,
            "description": description,
            "layout_relative_path": layout_relative_path,
            "layout_path_mode": layout_path_mode,
            "built_in": built_in,
        }

    def _normalize_registry_payload(self, payload):
        candidate = dict(payload) if isinstance(payload, dict) else {}
        hidden_ids = set(self.get_hidden_builtin_forms())
        packaged_builtins = self._packaged_builtin_form_records()
        builtin_ids = {record["id"] for record in packaged_builtins}

        normalized_forms = []
        seen_ids = set()

        for record in candidate.get("forms", []):
            normalized_record = self._normalize_form_record(record, seen_ids, builtin_ids=builtin_ids)
            if normalized_record is None:
                continue
            if normalized_record.get("built_in") and normalized_record["id"] in hidden_ids:
                continue
            normalized_forms.append(normalized_record)
            seen_ids.add(normalized_record["id"])

        for builtin_record in packaged_builtins:
            if builtin_record["id"] in hidden_ids or builtin_record["id"] in seen_ids:
                continue
            if builtin_record["id"] == DEFAULT_FORM_ID:
                normalized_forms.insert(0, builtin_record)
            else:
                normalized_forms.append(builtin_record)
            seen_ids.add(builtin_record["id"])

        raw_active_id = candidate.get("active_form_id")
        active_form_id = self.canonical_form_id(raw_active_id) if raw_active_id else None
        if active_form_id not in seen_ids:
            if DEFAULT_FORM_ID in seen_ids:
                active_form_id = DEFAULT_FORM_ID
            elif normalized_forms:
                active_form_id = normalized_forms[0]["id"]
            else:
                active_form_id = None

        return {
            "schema_version": 2,
            "active_form_id": active_form_id,
            "forms": normalized_forms,
        }

    def _read_registry_payload(self):
        registry_read_path = self.data_registry.resolve_read_path("form_definitions")
        if not os.path.exists(registry_read_path):
            return self._default_registry_payload()
        with open(registry_read_path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def _write_registry_payload(self, payload):
        _FORM_REGISTRY_PAYLOAD_CACHE.pop(os.path.abspath(self.registry_path), None)
        return write_json_with_backup(
            self.registry_path,
            payload,
            backup_dir=self.registry_backup_dir,
            keep_count=12,
        )

    def get_registry(self):
        abs_reg_path = os.path.abspath(self.registry_path)
        settings_path = self.data_registry.resolve_read_path("settings")
        cache_sig = (
            _file_stat_sig(abs_reg_path),
            _file_stat_sig(settings_path) if settings_path else None,
        )
        cached = _FORM_REGISTRY_PAYLOAD_CACHE.get(abs_reg_path)
        if cached is not None and cached[0] == cache_sig and cache_sig[0] is not None:
            return deepcopy(cached[1])

        raw_payload = self._read_registry_payload()
        normalized_payload = self._normalize_registry_payload(raw_payload)
        if normalized_payload != raw_payload or not os.path.exists(self.registry_path):
            self._write_registry_payload(normalized_payload)
            cache_sig = (
                _file_stat_sig(abs_reg_path),
                _file_stat_sig(settings_path) if settings_path else None,
            )
        _FORM_REGISTRY_PAYLOAD_CACHE[abs_reg_path] = (cache_sig, deepcopy(normalized_payload))
        return normalized_payload

    def resolve_load_path(self, form_record):
        form_id = str(form_record.get("id") or "").strip()
        package_paths = self.get_package_paths(form_id) if form_id else {}
        if package_paths and os.path.exists(package_paths["form_path"]):
            return package_paths["form_path"]
        if form_id == DEFAULT_FORM_ID:
            return self.data_registry.resolve_read_path("layout_config")
        relative_path = form_record.get("layout_relative_path", self._build_default_relative_path(form_id))
        if form_record.get("layout_path_mode") == "local_or_resource":
            resolved = local_or_resource_path(relative_path)
            if os.path.exists(resolved):
                return resolved
            bundled = resource_path(relative_path)
            if os.path.exists(bundled):
                return bundled
        external_candidate = external_path(relative_path)
        if os.path.exists(external_candidate):
            return external_candidate
        if package_paths and os.path.exists(package_paths["legacy_layout_path"]):
            return package_paths["legacy_layout_path"]
        return external_candidate

    def resolve_save_path(self, form_record):
        form_id = str(form_record.get("id") or "").strip()
        relative_path = str(form_record.get("layout_relative_path") or "").strip().replace("\\", "/")
        if form_id == DEFAULT_FORM_ID and relative_path in {"", self.default_layout_relative_path}:
            package_paths = self.get_package_paths(form_id)
            if os.path.exists(package_paths["form_path"]):
                return package_paths["form_path"]
            return self.data_registry.resolve_write_path("layout_config")
        if not relative_path:
            relative_path = self._build_default_relative_path(form_id)
        return external_path(relative_path)

    def resolve_backup_dir(self, form_record):
        form_id = str(form_record.get("id") or DEFAULT_FORM_ID).strip() or DEFAULT_FORM_ID
        if form_id == DEFAULT_FORM_ID:
            return self.data_registry.resolve_backup_dir("layout_config")
        return ensure_external_directory(os.path.join("data", "backups", "layouts", form_id))

    def enrich_form_record(self, form_record, active_form_id=None):
        enriched = dict(form_record)
        form_id = str(enriched.get("id") or "").strip()
        package_paths = self.get_package_paths(form_id) if form_id else {}
        enriched["package_dir"] = package_paths.get("package_dir", "")
        enriched["form_path"] = package_paths.get("form_path", "")
        enriched["calculations_path"] = package_paths.get("calculations_path", "")
        enriched["shift_config_path"] = package_paths.get("shift_config_path", "")
        enriched["lookups_path"] = package_paths.get("lookups_path", "")
        enriched["template_path"] = package_paths.get("template_path", "")
        enriched["load_path"] = self.resolve_load_path(form_record)
        enriched["save_path"] = self.resolve_save_path(form_record)
        enriched["backup_dir"] = self.resolve_backup_dir(form_record)
        enriched["is_active"] = enriched.get("id") == active_form_id
        return enriched

    def list_forms(self):
        registry = self.get_registry()
        active_form_id = registry.get("active_form_id")
        return [self.enrich_form_record(form_record, active_form_id=active_form_id) for form_record in registry.get("forms", [])]

    def get_form(self, form_id=None):
        registry = self.get_registry()
        forms = registry.get("forms", [])
        if form_id is None:
            active_id = registry.get("active_form_id")
            if not forms or not active_id:
                return None
            requested_form_id = self.canonical_form_id(active_id)
        else:
            requested_form_id = self.canonical_form_id(form_id)
        for form_record in forms:
            if form_record.get("id") == requested_form_id:
                return self.enrich_form_record(form_record, active_form_id=registry.get("active_form_id"))
        raise ValueError(f"Form definition '{requested_form_id}' was not found.")

    def _get_form_record_index(self, registry, form_id):
        requested_form_id = self.canonical_form_id(form_id)
        for index, form_record in enumerate(registry.get("forms", [])):
            if form_record.get("id") == requested_form_id:
                return index, form_record
        raise ValueError(f"Form definition '{requested_form_id}' was not found.")

    def get_active_form(self):
        registry = self.get_registry()
        forms = registry.get("forms", [])
        if not forms:
            return None

        try:
            form_info = self.get_form(None)
            if form_info is not None:
                load_path = form_info.get("load_path") or self.resolve_load_path(form_info)
                if load_path and os.path.exists(load_path):
                    abs_load = os.path.abspath(load_path)
                    stat_sig = _file_stat_sig(abs_load)
                    if stat_sig is not None and _VALIDATED_FORM_JSON_CACHE.get(abs_load) == stat_sig:
                        return form_info
                    with open(load_path, "r", encoding="utf-8") as handle:
                        json.load(handle)
                    if stat_sig is not None:
                        _VALIDATED_FORM_JSON_CACHE[abs_load] = stat_sig
                    return form_info
        except Exception:
            pass

        for candidate in forms:
            enriched = self.enrich_form_record(candidate, active_form_id=candidate.get("id"))
            load_path = enriched.get("load_path")
            if load_path and os.path.exists(load_path):
                try:
                    with open(load_path, "r", encoding="utf-8") as handle:
                        json.load(handle)
                    if registry.get("active_form_id") != candidate.get("id"):
                        registry["active_form_id"] = candidate.get("id")
                        self._write_registry_payload(registry)
                    return enriched
                except Exception:
                    continue

        first_id = forms[0].get("id")
        return self.get_form(first_id) if first_id else None

    def load_form_config(self, form_id=None):
        form_info = self.get_form(form_id)
        if form_info is None:
            raise FileNotFoundError("No active form definition is available.")
        load_path = form_info["load_path"]
        if not os.path.exists(load_path):
            raise FileNotFoundError(f"Form layout config was not found: {load_path}")
        with open(load_path, "r", encoding="utf-8") as handle:
            return json.load(handle), form_info, load_path

    def activate_form(self, form_id):
        registry = self.get_registry()
        requested_form_id = self.canonical_form_id(form_id)
        available_ids = {form_record.get("id") for form_record in registry.get("forms", [])}
        if requested_form_id not in available_ids:
            raise ValueError(f"Form definition '{requested_form_id}' was not found.")
        if registry.get("active_form_id") != requested_form_id:
            registry["active_form_id"] = requested_form_id
            self._write_registry_payload(registry)
        return self.get_form(requested_form_id)

    def rename_form(self, form_id, name, description=None):
        registry = self.get_registry()
        index, form_record = self._get_form_record_index(registry, form_id)
        if form_record.get("built_in"):
            raise ValueError("The built-in default form cannot be renamed.")

        form_name = str(name or "").strip()
        if not form_name:
            raise ValueError("Form name is required.")

        registry["forms"][index]["name"] = form_name
        if description is not None:
            registry["forms"][index]["description"] = str(description or "").strip()

        normalized_payload = self._normalize_registry_payload(registry)
        self._write_registry_payload(normalized_payload)
        return self.get_form(form_record.get("id"))

    def _build_unique_form_id(self, name):
        registry = self.get_registry()
        existing_ids = {form_record.get("id") for form_record in registry.get("forms", [])}
        existing_ids.update(self.get_hidden_builtin_forms())
        base_id = self.normalize_form_id(name)
        if base_id not in existing_ids:
            return base_id

        index = 2
        while True:
            candidate_id = f"{base_id}_{index}"
            if candidate_id not in existing_ids:
                return candidate_id
            index += 1

    def create_form(self, name, config, description="", activate=False):
        form_name = str(name or "").strip()
        if not form_name:
            raise ValueError("Form name is required.")

        form_id = self._build_unique_form_id(form_name)
        relative_path = self._build_default_relative_path(form_id)
        save_path = external_path(relative_path)
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        normalized_config = self._ensure_calculation_metadata(config, form_id)
        write_json_with_backup(
            save_path,
            normalized_config,
            backup_dir=ensure_external_directory(os.path.join("data", "backups", "layouts", form_id)),
            keep_count=12,
        )

        calculations_relative_path = self._build_default_calculations_relative_path(form_id)
        calculations_path = external_path(calculations_relative_path)
        os.makedirs(os.path.dirname(calculations_path), exist_ok=True)
        if not os.path.exists(calculations_path):
            write_json_with_backup(
                calculations_path,
                self._build_default_calculation_payload(),
                backup_dir=self._build_calculation_backup_dir(form_id),
                keep_count=12,
            )

        registry = self.get_registry()
        registry.setdefault("forms", []).append(
            {
                "id": form_id,
                "name": form_name,
                "description": str(description or "").strip(),
                "layout_relative_path": relative_path,
                "layout_path_mode": "external",
                "built_in": False,
            }
        )
        if activate or not registry.get("active_form_id"):
            registry["active_form_id"] = form_id
        self._write_registry_payload(self._normalize_registry_payload(registry))
        return self.get_form(form_id)

    def duplicate_form(self, source_form_id, name, description=None, activate=False):
        source_form = self.get_form(source_form_id)
        config, _form_info, _source_path = self.load_form_config(source_form_id)
        if description is None:
            description = source_form.get("description", "")
        created = self.create_form(name, config, description=description, activate=activate)
        source_paths = self.get_package_paths(source_form.get("id") or source_form_id)
        dest_paths = self.get_package_paths(created["id"])
        for key in ("calculations_path", "shift_config_path", "lookups_path", "template_path"):
            src = source_paths.get(key)
            dst = dest_paths.get(key)
            if src and dst and os.path.exists(src):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
        return created

    def delete_form(self, form_id):
        registry = self.get_registry()
        index, form_record = self._get_form_record_index(registry, form_id)
        deleted_form = self.enrich_form_record(form_record, active_form_id=registry.get("active_form_id"))
        is_builtin = bool(form_record.get("built_in"))

        del registry["forms"][index]
        if is_builtin:
            hidden_ids = self.get_hidden_builtin_forms()
            if deleted_form["id"] not in hidden_ids:
                hidden_ids.append(deleted_form["id"])
                self._save_hidden_builtin_forms(hidden_ids)

        active_changed = registry.get("active_form_id") == deleted_form.get("id")
        if active_changed:
            remaining = registry.get("forms", [])
            registry["active_form_id"] = remaining[0]["id"] if remaining else None

        normalized_payload = self._normalize_registry_payload(registry)
        self._write_registry_payload(normalized_payload)

        if not is_builtin:
            save_path = deleted_form.get("save_path")
            if save_path and os.path.exists(save_path):
                os.remove(save_path)

            package_paths = self.get_package_paths(deleted_form.get("id") or "")
            for optional_path in (
                package_paths.get("form_path"),
                package_paths.get("legacy_layout_path"),
                package_paths.get("calculations_path"),
                package_paths.get("shift_config_path"),
                package_paths.get("lookups_path"),
                package_paths.get("template_path"),
            ):
                if optional_path and os.path.exists(optional_path):
                    os.remove(optional_path)

            layout_dir = package_paths.get("package_dir") or os.path.dirname(str(save_path or ""))
            if layout_dir and os.path.isdir(layout_dir):
                try:
                    if not os.listdir(layout_dir):
                        os.rmdir(layout_dir)
                except Exception:
                    pass

        next_active_id = normalized_payload.get("active_form_id")
        return {
            "deleted_form": deleted_form,
            "active_form": self.get_form(next_active_id) if next_active_id else None,
            "active_changed": active_changed,
            "soft_deleted": is_builtin,
        }

    def restore_builtin_forms(self, form_ids=None):
        current_hidden = self.get_hidden_builtin_forms()
        if form_ids is None:
            restored_ids = list(current_hidden)
            self._save_hidden_builtin_forms([])
        else:
            requested = {self.canonical_form_id(fid) for fid in form_ids if str(fid or "").strip()}
            restored_ids = [fid for fid in current_hidden if fid in requested]
            remaining_hidden = [fid for fid in current_hidden if fid not in requested]
            self._save_hidden_builtin_forms(remaining_hidden)

        registry = self.get_registry()
        if not registry.get("active_form_id") and registry.get("forms"):
            registry["active_form_id"] = registry["forms"][0]["id"]
            self._write_registry_payload(registry)

        return {
            "restored_ids": restored_ids,
            "active_form": self.get_active_form(),
            "forms": self.list_forms(),
        }

    def _upgrade_legacy_form_payload(self, form_payload):
        """Materialize explicit sections and row fields for legacy pre-2.5.8 form JSONs during migration."""
        upgraded = deepcopy(form_payload) if isinstance(form_payload, dict) else {}
        existing_sections = upgraded.get("sections")
        if isinstance(existing_sections, list) and existing_sections:
            return upgraded

        from app.data_handler_service import (
            DEFAULT_DOWNTIME_ROW_FIELDS,
            DEFAULT_PRODUCTION_ROW_FIELDS,
            DEFAULT_SECTIONS,
        )

        default_section_by_id = {
            str(sec.get("id") or "").strip().lower(): deepcopy(sec)
            for sec in DEFAULT_SECTIONS
            if isinstance(sec, dict)
        }
        migrated_sections = []
        if "header_fields" in upgraded and "header" in default_section_by_id:
            migrated_sections.append(default_section_by_id["header"])
        if ("production_mapping" in upgraded or "production_row_fields" in upgraded) and "production" in default_section_by_id:
            migrated_sections.append(default_section_by_id["production"])
            if not upgraded.get("production_row_fields"):
                upgraded["production_row_fields"] = deepcopy(DEFAULT_PRODUCTION_ROW_FIELDS)
        if ("downtime_mapping" in upgraded or "downtime_row_fields" in upgraded) and "downtime" in default_section_by_id:
            migrated_sections.append(default_section_by_id["downtime"])
            if not upgraded.get("downtime_row_fields"):
                upgraded["downtime_row_fields"] = deepcopy(DEFAULT_DOWNTIME_ROW_FIELDS)

        if migrated_sections:
            upgraded["sections"] = migrated_sections
        return upgraded

    def has_pending_legacy_migration(self):
        registry = self.get_registry()
        for record in registry.get("forms", []):
            form_id = record.get("id")
            if not form_id:
                continue
            package_paths = self.get_package_paths(form_id)
            if not os.path.exists(package_paths["form_path"]):
                source_path = self.resolve_load_path(record)
                if source_path and os.path.exists(source_path):
                    return True
        return False

    def ensure_legacy_forms_migrated(self):
        if self.has_pending_legacy_migration():
            return self.migrate_legacy_forms()
        return {"migrated_forms": [], "skipped_forms": [], "backup_dir": None}

    def migrate_legacy_forms(self):
        registry = self.get_registry()
        forms = registry.get("forms", [])
        migrated_forms = []
        skipped_forms = []
        backup_dir = None

        def _ensure_backup_dir():
            nonlocal backup_dir
            if backup_dir is None:
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                backup_dir = ensure_external_directory(
                    os.path.join("data", "backups", "forms", f"migration_{stamp}")
                )
                if os.path.exists(self.registry_path):
                    shutil.copy2(self.registry_path, os.path.join(backup_dir, "form_definitions.json"))
            return backup_dir

        registry_changed = False
        for record in forms:
            form_id = record.get("id")
            if not form_id:
                continue
            package_paths = self.get_package_paths(form_id)
            target_form_path = package_paths["form_path"]
            if os.path.exists(target_form_path):
                expected_rel = package_paths["form_relative_path"]
                if record.get("layout_relative_path") != expected_rel:
                    record["layout_relative_path"] = expected_rel
                    record["layout_path_mode"] = "external"
                    registry_changed = True
                skipped_forms.append(form_id)
                continue

            source_path = self.resolve_load_path(record)
            if not source_path or not os.path.exists(source_path):
                skipped_forms.append(form_id)
                continue

            current_backup_dir = _ensure_backup_dir()
            backup_form_dir = os.path.join(current_backup_dir, form_id)
            os.makedirs(backup_form_dir, exist_ok=True)
            shutil.copy2(source_path, os.path.join(backup_form_dir, os.path.basename(source_path)))

            os.makedirs(package_paths["package_dir"], exist_ok=True)
            with open(source_path, "r", encoding="utf-8") as handle:
                form_payload = json.load(handle)

            upgraded_payload = self._upgrade_legacy_form_payload(form_payload)
            normalized_payload = self._ensure_calculation_metadata(upgraded_payload, form_id)
            write_json_with_backup(
                target_form_path,
                normalized_payload,
                backup_dir=ensure_external_directory(os.path.join("data", "backups", "layouts", form_id)),
                keep_count=12,
            )

            if form_id == DEFAULT_FORM_ID and not os.path.exists(package_paths["calculations_path"]):
                legacy_calc_path = self.data_registry.resolve_read_path("production_log_calculations")
                if legacy_calc_path and os.path.exists(legacy_calc_path):
                    shutil.copy2(legacy_calc_path, os.path.join(backup_form_dir, os.path.basename(legacy_calc_path)))
                    shutil.copy2(legacy_calc_path, package_paths["calculations_path"])

            record["layout_relative_path"] = package_paths["form_relative_path"]
            record["layout_path_mode"] = "external"
            registry_changed = True
            migrated_forms.append(form_id)

        if registry_changed:
            self._write_registry_payload(self._normalize_registry_payload(registry))

        return {
            "migrated_forms": migrated_forms,
            "skipped_forms": skipped_forms,
            "backup_dir": backup_dir,
        }
