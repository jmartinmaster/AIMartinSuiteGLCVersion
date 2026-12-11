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
import ast
from datetime import date, datetime
import math
import operator

__module_name__ = "Safe Expression Evaluator"
__version__ = "1.1.0"


class SafeExpressionError(ValueError):
    pass


def _parse_date_value(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%m-%d-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _parse_hhmm_minutes(value):
    digits = "".join(ch for ch in str(value or "").strip() if ch.isdigit())
    if len(digits) == 3:
        digits = "0" + digits
    if len(digits) != 4:
        return None
    hours = int(digits[:2])
    minutes = int(digits[2:])
    if hours < 0 or hours > 23 or minutes < 0 or minutes > 59:
        return None
    return (hours * 60) + minutes


def _format_hhmm_minutes(total_minutes):
    wrapped = int(round(total_minutes)) % (24 * 60)
    hours, minutes = divmod(wrapped, 60)
    return f"{hours:02d}{minutes:02d}"


def _compute_shift_window_from_config(shift_value, hours_value, shift_config=None):
    shift_text = str(shift_value or "").strip()
    try:
        hours_float = float(str(hours_value or "").strip())
    except (TypeError, ValueError):
        return None, None
    if not shift_text or hours_float <= 0:
        return None, None

    cfg = shift_config if isinstance(shift_config, dict) else {}
    anchor_mode = str(cfg.get(f"shift_{shift_text}_anchor_mode") or "").strip().lower()
    reference_time = str(cfg.get(f"shift_{shift_text}_reference_time") or "").strip()

    # Optional structured shifts dict: {"shifts": {"1": {"anchor_mode": "start", "reference_time": "0600"}}}
    if (not anchor_mode or not reference_time) and isinstance(cfg.get("shifts"), dict):
        shift_entry = cfg["shifts"].get(shift_text)
        if isinstance(shift_entry, dict):
            anchor_mode = anchor_mode or str(shift_entry.get("anchor_mode") or "").strip().lower()
            reference_time = reference_time or str(shift_entry.get("reference_time") or "").strip()

    if not anchor_mode or not reference_time:
        return None, None

    ref_minutes = _parse_hhmm_minutes(reference_time)
    if ref_minutes is None:
        return None, None

    duration_minutes = int(round(hours_float * 60.0))
    if anchor_mode == "start":
        start_min = ref_minutes
        end_min = start_min + duration_minutes
    elif anchor_mode == "end":
        end_min = ref_minutes
        start_min = end_min - duration_minutes
    elif anchor_mode == "midpoint":
        half_duration = duration_minutes / 2.0
        start_min = int(round(ref_minutes - half_duration))
        end_min = start_min + duration_minutes
    else:
        return None, None

    return _format_hhmm_minutes(start_min), _format_hhmm_minutes(end_min)


def _to_float(value, default=0.0):
    try:
        text = str(value or "").strip()
        if not text:
            return float(default)
        return float(text)
    except (TypeError, ValueError):
        return float(default)


def _to_int(value, default=0):
    try:
        return int(round(_to_float(value, default=default)))
    except (TypeError, ValueError):
        return int(default)


def build_standard_formula_functions(shift_config=None, section_rows=None):
    """Build the sandboxed standard function table for declarative form formulas."""
    rows_by_section = section_rows if isinstance(section_rows, dict) else {}

    def _resolve_rows(rows_or_name):
        if isinstance(rows_or_name, list):
            return rows_or_name
        if isinstance(rows_or_name, str):
            return rows_by_section.get(rows_or_name, [])
        return []

    def julian_day(date_value):
        parsed = _parse_date_value(date_value)
        if parsed is None:
            return ""
        return parsed.timetuple().tm_yday

    def shift_start(shift_value, hours_value, config=None):
        start_clock, _ = _compute_shift_window_from_config(
            shift_value,
            hours_value,
            shift_config=config if isinstance(config, dict) else shift_config,
        )
        return start_clock or ""

    def shift_end(shift_value, hours_value, config=None):
        _, end_clock = _compute_shift_window_from_config(
            shift_value,
            hours_value,
            shift_config=config if isinstance(config, dict) else shift_config,
        )
        return end_clock or ""

    def sum_column(rows_or_name, field_id):
        total = 0.0
        for row in _resolve_rows(rows_or_name):
            if isinstance(row, dict):
                total += _to_float(row.get(field_id), default=0.0)
        return total

    def count_rows(rows_or_name, field_id=None):
        count = 0
        for row in _resolve_rows(rows_or_name):
            if not isinstance(row, dict):
                continue
            if field_id is None:
                if any(str(v or "").strip() for v in row.values()):
                    count += 1
            elif str(row.get(field_id) or "").strip():
                count += 1
        return count

    def avg_column(rows_or_name, field_id):
        values = []
        for row in _resolve_rows(rows_or_name):
            if isinstance(row, dict) and str(row.get(field_id) or "").strip():
                values.append(_to_float(row.get(field_id), default=0.0))
        return (sum(values) / len(values)) if values else 0.0

    def coalesce(*values):
        for val in values:
            if val is not None and str(val).strip() != "":
                return val
        return ""

    def if_else(condition, true_value, false_value):
        return true_value if bool(condition) else false_value

    def format_minutes(value):
        return f"{_to_int(value, default=0)} min"

    return {
        "julian_day": julian_day,
        "shift_start": shift_start,
        "shift_end": shift_end,
        "sum_column": sum_column,
        "count_rows": count_rows,
        "avg_column": avg_column,
        "coalesce": coalesce,
        "if_else": if_else,
        "format_minutes": format_minutes,
        "to_float": _to_float,
        "to_int": _to_int,
        "abs": abs,
        "min": min,
        "max": max,
        "round": round,
        "floor": math.floor,
        "ceil": math.ceil,
        "len": len,
        "str": str,
    }


class SafeExpressionEvaluator:
    _BINARY_OPERATORS = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
    }
    _UNARY_OPERATORS = {
        ast.UAdd: operator.pos,
        ast.USub: operator.neg,
        ast.Not: operator.not_,
    }
    _COMPARISON_OPERATORS = {
        ast.Eq: operator.eq,
        ast.NotEq: operator.ne,
        ast.Lt: operator.lt,
        ast.LtE: operator.le,
        ast.Gt: operator.gt,
        ast.GtE: operator.ge,
    }
    _ALLOWED_CONSTANT_TYPES = (int, float, str, bool, type(None))

    def evaluate(self, expression, names=None, functions=None):
        try:
            parsed = ast.parse(str(expression or "").strip(), mode="eval")
        except SyntaxError as exc:
            raise SafeExpressionError(str(exc)) from exc
        return self._evaluate_node(
            parsed.body,
            names=names if isinstance(names, dict) else {},
            functions=functions if isinstance(functions, dict) else {},
        )

    def evaluate_with_standard_helpers(
        self,
        expression,
        names=None,
        extra_functions=None,
        shift_config=None,
        section_rows=None,
    ):
        functions = build_standard_formula_functions(
            shift_config=shift_config,
            section_rows=section_rows,
        )
        if isinstance(extra_functions, dict):
            functions.update(extra_functions)
        return self.evaluate(expression, names=names, functions=functions)

    def _evaluate_node(self, node, names, functions):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, self._ALLOWED_CONSTANT_TYPES):
                return node.value
            raise SafeExpressionError(f"Unsupported constant type: {type(node.value).__name__}")

        if isinstance(node, ast.Name):
            if node.id in names:
                return names[node.id]
            raise SafeExpressionError(f"Unknown name '{node.id}'")

        if isinstance(node, ast.BinOp):
            operator_fn = self._BINARY_OPERATORS.get(type(node.op))
            if operator_fn is None:
                raise SafeExpressionError(f"Unsupported binary operator: {type(node.op).__name__}")
            return operator_fn(
                self._evaluate_node(node.left, names, functions),
                self._evaluate_node(node.right, names, functions),
            )

        if isinstance(node, ast.UnaryOp):
            operator_fn = self._UNARY_OPERATORS.get(type(node.op))
            if operator_fn is None:
                raise SafeExpressionError(f"Unsupported unary operator: {type(node.op).__name__}")
            return operator_fn(self._evaluate_node(node.operand, names, functions))

        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                result = True
                for value_node in node.values:
                    result = self._evaluate_node(value_node, names, functions)
                    if not result:
                        return result
                return result
            if isinstance(node.op, ast.Or):
                result = False
                for value_node in node.values:
                    result = self._evaluate_node(value_node, names, functions)
                    if result:
                        return result
                return result
            raise SafeExpressionError(f"Unsupported boolean operator: {type(node.op).__name__}")

        if isinstance(node, ast.IfExp):
            condition = self._evaluate_node(node.test, names, functions)
            branch = node.body if condition else node.orelse
            return self._evaluate_node(branch, names, functions)

        if isinstance(node, ast.Compare):
            left_value = self._evaluate_node(node.left, names, functions)
            for operator_node, comparator_node in zip(node.ops, node.comparators):
                operator_fn = self._COMPARISON_OPERATORS.get(type(operator_node))
                if operator_fn is None:
                    raise SafeExpressionError(f"Unsupported comparison operator: {type(operator_node).__name__}")
                right_value = self._evaluate_node(comparator_node, names, functions)
                if not operator_fn(left_value, right_value):
                    return False
                left_value = right_value
            return True

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise SafeExpressionError("Only direct helper function calls are allowed")
            function = functions.get(node.func.id)
            if not callable(function):
                raise SafeExpressionError(f"Unknown function '{node.func.id}'")
            args = [self._evaluate_node(arg, names, functions) for arg in node.args]
            kwargs = {}
            for keyword in node.keywords:
                if keyword.arg is None:
                    raise SafeExpressionError("Starred keyword arguments are not allowed")
                kwargs[keyword.arg] = self._evaluate_node(keyword.value, names, functions)
            return function(*args, **kwargs)

        if isinstance(node, ast.Tuple):
            return tuple(self._evaluate_node(element, names, functions) for element in node.elts)

        if isinstance(node, ast.List):
            return [self._evaluate_node(element, names, functions) for element in node.elts]

        raise SafeExpressionError(f"Unsupported expression node: {type(node).__name__}")
