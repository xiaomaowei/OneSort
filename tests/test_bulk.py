from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

from modules.app_scanner import drawer_position
from modules.bulk import live_rows, reconcile_singletons, write_layout
from modules.classifier import load_json
from modules.oneui_controller import LAUNCHER


class BulkLayoutTests(unittest.TestCase):
    def test_records_verified_and_ungrouped_apps(self):
        rows = [
            {"name": "A", "package_name": "example.a", "folder": "工具"},
            {"name": "B", "package_name": "example.b", "folder": None},
        ]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            write_layout(root, rows, "測試狀態", root, ["工具"])
            layout = load_json(root / "data" / "folder_layout.json")
            self.assertEqual(layout["app_count"], 2)
            self.assertEqual(layout["verified_categories"], ["工具"])
            self.assertEqual(layout["folders"]["工具"][0]["package_name"], "example.a")
            self.assertEqual(layout["ungrouped_apps"][0]["name"], "B")

    def test_preflight_rejects_a_missing_app(self):
        plan = {"apps": [{"name": "A", "package_name": "example.a", "folder": None,
                          "category": "工具", "action": "移入新資料夾"}]}
        with self.assertRaises(RuntimeError):
            live_rows(plan, {"icons": [], "folders": []})

    def test_records_launcher_dissolving_an_old_singleton(self):
        state = {
            "before": {"folders": [{"name": "舊分類", "app_count": 3}]},
            "rows": [{"name": "A", "package_name": "example.a", "folder": "舊分類",
                      "target": "舊分類", "category": "單一分類"}],
        }
        reconcile_singletons(state, {"folders": [], "icons": [{"name": "A", "folder": None}]})
        self.assertIsNone(state["rows"][0]["folder"])
        self.assertEqual(state["launcher_adjustments"][0]["folder"], "舊分類")

    def test_single_page_drawer_has_no_indicator_dots(self):
        tree = ET.fromstring(f'<hierarchy><node resource-id="{LAUNCHER}:id/apps_screen">'
                             f'<node resource-id="{LAUNCHER}:id/cell_layout"/>'
                             f'<node resource-id="{LAUNCHER}:id/applist_page_indicator"/>'
                             '</node></hierarchy>')
        self.assertEqual(drawer_position(tree), (1, 1))
