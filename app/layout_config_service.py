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

from app.external_data_registry import ExternalDataRegistry
from app.form_definition_registry import FormDefinitionRegistry
from app.persistence import write_json_with_backup, write_text_with_backup


__module_name__ = "Layout Config Service"
__version__ = "1.1.0"


class LayoutConfigService:
    def __init__(self):
        self.data_registry = ExternalDataRegistry()
        self.registry = FormDefinitionRegistry()
        self.registry.ensure_legacy_forms_migrated()
        self.local_config = self.data_registry.resolve_write_path("layout_config")
        self.internal_config = self.data_registry.resolve_resource_path("layout_config") or self.data_registry.resolve_read_path("layout_config")
        self.active_form_info = None
        self.config_path = None
        self.save_path = None
        self._refresh_active_form_info()

    def _refresh_active_form_info(self):
        self.active_form_info = self.registry.get_active_form()
        if isinstance(self.active_form_info, dict):
            self.config_path = self.active_form_info.get("load_path")
            self.save_path = self.active_form_info.get("save_path")
        else:
            self.config_path = None
            self.save_path = None
        return self.active_form_info

    def get_active_form_info(self):
        active = self._refresh_active_form_info()
        return dict(active) if isinstance(active, dict) else None

    def get_form_info(self, form_id):
        info = self.registry.get_form(form_id)
        return dict(info) if isinstance(info, dict) else None

    def list_forms(self):
        return self.registry.list_forms()

    def restore_builtin_forms(self, form_ids=None):
        result = self.registry.restore_builtin_forms(form_ids=form_ids)
        self._refresh_active_form_info()
        return result

    def migrate_legacy_forms(self):
        result = self.registry.migrate_legacy_forms()
        self._refresh_active_form_info()
        return result

    def activate_form(self, form_id):
        form_info = self.registry.activate_form(form_id)
        self._refresh_active_form_info()
        return form_info

    def create_form(self, name, config, description="", activate=False):
        form_info = self.registry.create_form(name, config, description=description, activate=activate)
        self._refresh_active_form_info()
        return form_info

    def rename_form(self, form_id, name, description=None):
        form_info = self.registry.rename_form(form_id, name, description=description)
        self._refresh_active_form_info()
        return form_info

    def duplicate_form(self, source_form_id, name, description=None, activate=False):
        form_info = self.registry.duplicate_form(source_form_id, name, description=description, activate=activate)
        self._refresh_active_form_info()
        return form_info

    def delete_form(self, form_id):
        result = self.registry.delete_form(form_id)
        self._refresh_active_form_info()
        return result

    def read_config(self, file_path):
        with open(file_path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def read_text(self, file_path):
        with open(file_path, "r", encoding="utf-8") as handle:
            return handle.read()

    def load_current(self):
        self._refresh_active_form_info()
        if not self.config_path:
            return None, None
        if not os.path.exists(self.config_path):
            raise FileNotFoundError(f"Layout config was not found: {self.config_path}")
        return self.read_config(self.config_path), self.config_path

    def load_form(self, form_id=None, form_info=None):
        resolved_form_info = dict(form_info) if isinstance(form_info, dict) else self.get_form_info(form_id)
        if not isinstance(resolved_form_info, dict):
            raise FileNotFoundError("No active form definition is available.")
        load_path = resolved_form_info["load_path"]
        if not os.path.exists(load_path):
            raise FileNotFoundError(f"Layout config was not found: {load_path}")
        self.config_path = load_path
        self.save_path = resolved_form_info["save_path"]
        return self.read_config(load_path), load_path

    def load_form_text(self, form_id=None, form_info=None):
        resolved_form_info = dict(form_info) if isinstance(form_info, dict) else self.get_form_info(form_id)
        if not isinstance(resolved_form_info, dict):
            raise FileNotFoundError("No active form definition is available.")
        load_path = resolved_form_info["load_path"]
        if not os.path.exists(load_path):
            raise FileNotFoundError(f"Layout config was not found: {load_path}")
        self.config_path = load_path
        self.save_path = resolved_form_info["save_path"]
        return self.read_text(load_path), load_path

    def load_default(self):
        if not os.path.exists(self.internal_config):
            raise FileNotFoundError(f"Default layout config was not found: {self.internal_config}")
        return self.read_config(self.internal_config), self.internal_config

    def load_default_text(self):
        if not os.path.exists(self.internal_config):
            raise FileNotFoundError(f"Default layout config was not found: {self.internal_config}")
        return self.read_text(self.internal_config), self.internal_config

    def save_config(self, config, form_info=None):
        resolved_form_info = dict(form_info) if isinstance(form_info, dict) else self._refresh_active_form_info()
        backup_info = write_json_with_backup(
            resolved_form_info["save_path"],
            config,
            backup_dir=resolved_form_info["backup_dir"],
            keep_count=12,
        )
        self.config_path = resolved_form_info["save_path"]
        self.save_path = resolved_form_info["save_path"]
        return backup_info

    def save_config_text(self, text, form_info=None):
        resolved_form_info = dict(form_info) if isinstance(form_info, dict) else self._refresh_active_form_info()
        backup_info = write_text_with_backup(
            resolved_form_info["save_path"],
            str(text or ""),
            backup_dir=resolved_form_info["backup_dir"],
            keep_count=12,
        )
        self.config_path = resolved_form_info["save_path"]
        self.save_path = resolved_form_info["save_path"]
        return backup_info
