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
import os

from app.utils import local_or_resource_path

__module_name__ = "Help Viewer Documents"
__version__ = "1.0.2"

DOC_GROUPS = {
    "user_guide": {
        "sections": [
            ("Overview", "docs/help/user_guide.md"),
            ("Form Loader", "docs/help/user_guide_production_log.md"),
            ("Rate Manager", "docs/help/user_guide_rate_manager.md"),
            ("Layout Manager", "docs/help/user_guide_layout_manager.md"),
            ("Layout Manager: Form Creation and Editing", "docs/help/user_guide_layout_manager_form_authoring.md"),
            ("Settings Manager", "docs/help/user_guide_settings_manager.md"),
            ("Backup / Recovery", "docs/help/user_guide_recovery_viewer.md"),
            ("Update Manager", "docs/help/user_guide_update_manager.md"),
        ],
    },
}

DOC_INDEX = [
    ("User Guide", "docs/help/user_guide.md"),
    ("App Icons", "docs/help/app_icons.md"),
    ("Form Definitions", "docs/help/form_definitions.md"),
    ("Layout Manager Form Authoring", "docs/help/user_guide_layout_manager_form_authoring.md"),
    ("Layout JSON", "docs/help/layout_config.md"),
    ("Form Calculations", "docs/help/production_log_calculations.md"),
    ("Form Loader JSON Architecture", "docs/production_log_json_architecture.md"),
    ("Settings JSON", "docs/help/settings_json.md"),
    ("Rates JSON", "docs/help/rates_json.md"),
    ("Draft JSON", "docs/help/draft_json.md"),
    ("Hidden Modules", "docs/help/hidden_modules.md"),
    ("License", "docs/legal/LICENSE.txt"),
]


def get_doc_group_name(doc_groups, doc_path):
    for group_name, group in (doc_groups or {}).items():
        for _section_name, section_path in group.get("sections", []):
            if section_path == doc_path:
                return group_name
    return None


def get_document_meta_label(doc_path, group_name=None):
    if os.path.basename(doc_path).lower() == "license.txt":
        return "Bundled license"
    if group_name == "user_guide":
        return "User Guide section"
    return "Bundled guide"


_HELP_DOC_CACHE = {}


def read_help_document(relative_path):
    candidate = local_or_resource_path(relative_path)
    if os.path.exists(candidate):
        abs_path = os.path.abspath(candidate)
        try:
            st = os.stat(abs_path)
            stat_sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            stat_sig = None
        cached = _HELP_DOC_CACHE.get(abs_path)
        if stat_sig is not None and cached is not None and cached[0] == stat_sig:
            return cached[1]
        with open(abs_path, "r", encoding="utf-8") as handle:
            content = handle.read()
        if stat_sig is not None:
            _HELP_DOC_CACHE[abs_path] = (stat_sig, content)
        return content
    return f"Missing help document: {relative_path}"