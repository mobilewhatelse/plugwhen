"""Large attributes stay out of the recorder: the latest messages of the notice switch are not written to the database with
every change of the switch.

switch.py imports Home Assistant, so the unit test reads the class from the source (ast) instead."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"


def unrecorded(module: str, cls: str) -> set[str] | None:
    """The names in `_unrecorded_attributes = frozenset({...})` of a class, None if the class does not set it."""
    for node in ast.parse((PKG / module).read_text(encoding="utf-8")).body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for item in node.body:
                if isinstance(item, ast.Assign) and any(getattr(t, "id", "") == "_unrecorded_attributes" for t in item.targets):
                    call = item.value
                    assert isinstance(call, ast.Call) and getattr(call.func, "id", "") == "frozenset", ast.dump(call)
                    return set(ast.literal_eval(call.args[0]))
            return None
    raise AssertionError(f"{cls} not in {module}")


class UnrecordedTests(unittest.TestCase):
    def test_notice_switch_keeps_the_messages_out_of_the_database(self):
        self.assertEqual(unrecorded("switch.py", "NoticeSwitch"), {"recent", "messages_chart", "messages_alt"})

    def test_the_messages_are_still_an_attribute(self):
        """The dashboard reads them (state_attr ... 'recent'): only the recorder leaves them out."""
        self.assertIn('"recent": recent, "messages_chart": svg, "messages_alt": alt or None', (PKG / "switch.py").read_text(encoding="utf-8"))

    def test_sun_share_keeps_its_tables_out_of_the_database(self):
        """0.10.2: last charge, week, month and the sun windows change with every charge; the recorder keeps only the percent."""
        # L10 (0.11.0): the costs per charge and week and their chart too; the charge curve per band (0.11.0) as well
        self.assertEqual(unrecorded("sensor.py", "SunShareSensor"), {"last", "week", "month", "windows", "chart", "chart_alt",
                                                                     "costs", "cost_chart", "cost_chart_alt", "charge_curve"})
        src = (PKG / "sensor.py").read_text(encoding="utf-8")
        self.assertIn("SunShareSensor(plug, v),", src)
        for key in ("status", "can_measure", "charges", "last", "week", "month", "windows", "log_days"):
            self.assertIn(f'"{key}"', src)


if __name__ == "__main__":
    unittest.main()
