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
from app.models.rate_manager_model import RateManagerModel
from app.views.rate_manager_qt_view import RateManagerQtView

INFO = "info"
SUCCESS = "success"

__module_name__ = "Global Registry Editor Qt Controller"
__version__ = "2.0.0"


class RateManagerQtController:
    def __init__(self, parent=None, dispatcher=None):
        self.parent = parent
        self.dispatcher = dispatcher
        self.model = RateManagerModel()
        self.payload = self._build_view_payload()
        self.view = RateManagerQtView(self, self.payload, parent_widget=parent)
        self._refresh_datasets()
        self.refresh_table(initial=True)
        self.view.show()

    def __getattr__(self, attribute_name):
        view = self.__dict__.get("view")
        if view is None:
            raise AttributeError(attribute_name)
        return getattr(view, attribute_name)

    def _build_view_payload(self):
        dispatcher = self.dispatcher
        theme_tokens = dict(getattr(getattr(dispatcher, "view", None), "theme_tokens", {}) or {})
        return {
            "window_title": "Global Registry Editor [Global Application Registry]",
            "title": "Global Registry Editor",
            "subtitle": "[Global Application Registry] Manage Part Number Rates, Downtime Codes, and custom global lookup tables.",
            "theme_tokens": theme_tokens,
        }

    def _refresh_datasets(self):
        datasets = self.model.list_datasets()
        self.view.set_datasets(datasets, self.model.active_dataset_id)
        self.view.apply_dataset_metadata(self.model.get_active_dataset_meta())

    def _sync_shared_data(self):
        if hasattr(self.dispatcher, "shared_data"):
            self.dispatcher.shared_data["rates_count"] = len(self.model.rates)

    def show(self):
        self.view.show()
        self.view.raise_()
        self.view.activateWindow()

    def on_dataset_selected(self, dataset_id):
        try:
            meta = self.model.select_dataset(dataset_id)
            self.view.reset_form()
            self.view.apply_dataset_metadata(meta)
            self.refresh_table()
            self.view.set_status(f"Switched to dataset: {meta.get('name')}")
        except Exception as exc:
            self.view.show_error("Global Registry Editor", str(exc))

    def create_custom_dataset(self, name=None):
        try:
            if name is None:
                name, ok = self.view.prompt_new_dataset_name()
                if not ok or not name:
                    return None
            meta = self.model.create_custom_dataset(name)
            self.view.reset_form()
            self._refresh_datasets()
            self.refresh_table()
            self.show_toast("Dataset Created", f"Created global dataset '{meta['name']}'.", SUCCESS)
            return meta
        except Exception as exc:
            self.view.show_error("Global Registry Editor", str(exc))
            return None

    def delete_custom_dataset(self, dataset_id=None):
        try:
            deleted_id = self.model.delete_custom_dataset(dataset_id)
            self.view.reset_form()
            self._refresh_datasets()
            self.refresh_table()
            self.show_toast("Dataset Deleted", f"Deleted custom dataset '{deleted_id}'.", SUCCESS)
            return deleted_id
        except Exception as exc:
            self.view.show_error("Global Registry Editor", str(exc))
            return None

    def refresh_table(self, initial=False):
        rows = self.model.get_filtered_rates(self.view.get_search_text())
        self.view.refresh_table(rows)
        self._sync_shared_data()
        if initial:
            self.view.set_status("Global Registry Editor ready.")

    def on_search_changed(self):
        self.refresh_table()

    def show_toast(self, title, message, bootstyle=None):
        dispatcher = self.dispatcher
        show_toast = getattr(dispatcher, "show_toast", None)
        if callable(show_toast):
            show_toast(title, message, bootstyle)
        self.view.set_status(str(message or ""))

    def enter_edit_mode(self):
        try:
            part_key = self.view.get_selected_part()
            if not part_key:
                raise ValueError("Select an entry before editing.")
            edit_part, edit_rate = self.model.begin_edit(part_key)
            self.view.populate_edit_form(edit_part, edit_rate)
        except Exception as exc:
            self.view.show_error("Global Registry Editor", str(exc))

    def save_edit(self):
        try:
            _part, new_rate = self.view.get_form_values()
            self.model.save_edit(new_rate)
            self.view.reset_form()
            self.refresh_table()
            self.show_toast("Entry Saved", "Updated global registry entry.", INFO)
        except Exception as exc:
            self.view.show_error("Global Registry Editor", str(exc))

    def cancel_edit(self):
        self.model.cancel_edit()
        self.view.reset_form()

    def add_rate(self):
        try:
            part, rate = self.view.get_form_values()
            self.model.add_rate(part, rate)
            self.view.reset_form()
            self.refresh_table()
            self.show_toast("Entry Added", "Added global registry entry.", SUCCESS)
        except Exception as exc:
            self.view.show_error("Global Registry Editor", str(exc))

    def delete_rate(self):
        try:
            part_key = self.view.get_selected_part()
            if not part_key:
                raise ValueError("Select an entry before deleting.")
            self.model.delete_rate(part_key)
            self.view.reset_form()
            self.refresh_table()
            self.show_toast("Entry Deleted", "Removed global registry entry.", SUCCESS)
        except Exception as exc:
            self.view.show_error("Global Registry Editor", str(exc))

    def apply_theme(self):
        if self.dispatcher is not None:
            self.payload["theme_tokens"] = dict(getattr(getattr(self.dispatcher, "view", None), "theme_tokens", {}) or {})
        self.view.apply_theme(theme_tokens=self.payload.get("theme_tokens") or {})

    def handle_close(self):
        return None

    def on_hide(self):
        return None

    def on_unload(self):
        try:
            self.view.close()
        except Exception:
            pass
        if hasattr(self, "view") and self.view is not None:
            if hasattr(self.view, "controller"):
                self.view.controller = None
            self.view = None
        self.dispatcher = None
        self.parent = None
