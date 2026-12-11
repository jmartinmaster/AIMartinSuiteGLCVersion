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
import os
import re

from app.downtime_codes import (
    clear_downtime_code_cache,
    load_code_map,
    save_generic_options_source,
)
from app.external_data_registry import ExternalDataRegistry
from app.persistence import write_json_with_backup
from app.utils import ensure_external_directory, external_path

__module_name__ = "Global Registry Editor Model"
__version__ = "2.0.0"

BUILTIN_DATASETS = (
    {
        "id": "rates",
        "name": "Part Number Rates",
        "built_in": True,
        "key_label": "Part Number",
        "value_label": "Target Rate",
    },
    {
        "id": "downtime_codes",
        "name": "Downtime Codes",
        "built_in": True,
        "key_label": "Code",
        "value_label": "Description",
    },
)


class RateManagerModel:
    """Manages global application lookup registries (Part Rates, Downtime Codes, and Custom Global Tables)."""

    def __init__(self):
        self.data_registry = ExternalDataRegistry()
        self.data_file = self.data_registry.resolve_read_path("rates")
        self.save_path = self.data_registry.resolve_write_path("rates")
        self.custom_lookups_dir = ensure_external_directory(os.path.join("data", "config", "lookups"))
        self.custom_lookups_backup_dir = ensure_external_directory(os.path.join("data", "backups", "lookups"))
        self.active_dataset_id = "rates"
        self._last_saved_snapshots = {}
        self.rates = self.load_data()
        self._last_saved_snapshots[self.active_dataset_id] = dict(self.rates)
        self.editing_part = None

    def normalize_dataset_id(self, name):
        normalized = re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")
        if not normalized:
            raise ValueError("Dataset name is required.")
        if normalized[0].isdigit():
            normalized = f"table_{normalized}"
        return normalized[:64]

    def _custom_dataset_path(self, dataset_id):
        return external_path(os.path.join("data", "config", "lookups", f"{dataset_id}.json"))

    def list_datasets(self):
        datasets = [dict(item) for item in BUILTIN_DATASETS]
        seen = {item["id"] for item in datasets}
        if os.path.isdir(self.custom_lookups_dir):
            for entry in sorted(os.listdir(self.custom_lookups_dir)):
                if not entry.lower().endswith(".json"):
                    continue
                dataset_id = os.path.splitext(entry)[0].strip().lower()
                if not dataset_id or dataset_id in seen:
                    continue
                datasets.append(
                    {
                        "id": dataset_id,
                        "name": dataset_id.replace("_", " ").title(),
                        "built_in": False,
                        "key_label": "Key",
                        "value_label": "Value",
                    }
                )
                seen.add(dataset_id)
        return datasets

    def get_active_dataset_meta(self):
        for item in self.list_datasets():
            if item["id"] == self.active_dataset_id:
                return item
        return dict(BUILTIN_DATASETS[0])

    def select_dataset(self, dataset_id):
        normalized = str(dataset_id or "rates").strip().lower()
        available = {item["id"] for item in self.list_datasets()}
        if normalized not in available:
            raise ValueError(f"Global dataset '{normalized}' was not found.")
        self.active_dataset_id = normalized
        self.editing_part = None
        self.rates = self.load_data()
        self._last_saved_snapshots[self.active_dataset_id] = dict(self.rates)
        return self.get_active_dataset_meta()

    def create_custom_dataset(self, name):
        dataset_id = self.normalize_dataset_id(name)
        builtin_ids = {item["id"] for item in BUILTIN_DATASETS}
        if dataset_id in builtin_ids:
            raise ValueError(f"'{dataset_id}' is a built-in global dataset name.")
        target_path = self._custom_dataset_path(dataset_id)
        if os.path.exists(target_path):
            raise ValueError(f"Custom dataset '{dataset_id}' already exists.")
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        write_json_with_backup(
            target_path,
            {},
            backup_dir=self.custom_lookups_backup_dir,
            keep_count=12,
        )
        return self.select_dataset(dataset_id)

    def delete_custom_dataset(self, dataset_id=None):
        target_id = str(dataset_id or self.active_dataset_id or "").strip().lower()
        builtin_ids = {item["id"] for item in BUILTIN_DATASETS}
        if target_id in builtin_ids:
            raise ValueError("Built-in global datasets cannot be deleted.")
        target_path = self._custom_dataset_path(target_id)
        if not os.path.exists(target_path):
            raise ValueError(f"Custom dataset '{target_id}' was not found.")
        os.remove(target_path)
        if self.active_dataset_id == target_id:
            self.select_dataset("rates")
        return target_id

    def load_data(self):
        if self.active_dataset_id == "rates":
            if os.path.exists(self.data_file):
                try:
                    with open(self.data_file, "r", encoding="utf-8") as handle:
                        loaded = json.load(handle)
                    if isinstance(loaded, dict):
                        return {str(part): str(rate) for part, rate in loaded.items()}
                except Exception:
                    return {}
            return {}

        if self.active_dataset_id == "downtime_codes":
            try:
                loaded = load_code_map()
                if isinstance(loaded, dict):
                    return {str(code): str(desc) for code, desc in loaded.items()}
            except Exception:
                return {}
            return {}

        target_path = self._custom_dataset_path(self.active_dataset_id)
        if os.path.exists(target_path):
            try:
                with open(target_path, "r", encoding="utf-8") as handle:
                    loaded = json.load(handle)
                if isinstance(loaded, dict):
                    return {str(k): str(v) for k, v in loaded.items()}
            except Exception:
                return {}
        return {}

    def save_data(self):
        current_snapshot = dict(self.rates)
        if self._last_saved_snapshots.get(self.active_dataset_id) == current_snapshot:
            return {"skipped": True, "reason": "unchanged"}

        if self.active_dataset_id == "rates":
            backup_info = self.data_registry.save_json("rates", self.rates, keep_count=12)
            self.data_file = self.save_path
            self._last_saved_snapshots[self.active_dataset_id] = current_snapshot
            try:
                from app.models.production_log_model import ProductionLogModel

                ProductionLogModel.invalidate_global_rates_cache()
            except ImportError:
                pass
            return backup_info

        if self.active_dataset_id == "downtime_codes":
            save_generic_options_source("downtime_codes", current_snapshot)
            clear_downtime_code_cache()
            self._last_saved_snapshots[self.active_dataset_id] = current_snapshot
            return {"dataset": "downtime_codes"}

        target_path = self._custom_dataset_path(self.active_dataset_id)
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        result = write_json_with_backup(
            target_path,
            current_snapshot,
            backup_dir=self.custom_lookups_backup_dir,
            keep_count=12,
        )
        self._last_saved_snapshots[self.active_dataset_id] = current_snapshot
        return result

    def get_filtered_rates(self, search_text):
        search = str(search_text or "").lower().strip()
        filtered = []
        for part, rate in self.rates.items():
            part_str = str(part)
            rate_str = str(rate)
            if not search or search in part_str.lower() or search in rate_str.lower():
                filtered.append((part_str, rate_str))
        return filtered

    def begin_edit(self, part_key):
        if part_key not in self.rates:
            raise ValueError("Select a valid entry before editing.")
        self.editing_part = str(part_key)
        return self.editing_part, str(self.rates[self.editing_part])

    def cancel_edit(self):
        self.editing_part = None

    def save_edit(self, new_rate):
        if not self.editing_part:
            raise ValueError("No entry is currently being edited.")
        cleaned_rate = str(new_rate or "").strip()
        if not cleaned_rate:
            raise ValueError("Value cannot be empty.")
        self.rates[str(self.editing_part)] = cleaned_rate
        self.save_data()
        self.editing_part = None

    def add_rate(self, part, rate):
        cleaned_part = str(part or "").strip()
        cleaned_rate = str(rate or "").strip()
        if not cleaned_part or not cleaned_rate:
            raise ValueError("Both key and value are required.")
        self.rates[cleaned_part] = cleaned_rate
        self.save_data()

    def delete_rate(self, part_key):
        if part_key not in self.rates:
            raise ValueError("Select a valid entry before deleting.")
        del self.rates[part_key]
        self.save_data()
