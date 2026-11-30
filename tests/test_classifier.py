from collections import Counter
import unittest
from unittest.mock import Mock, patch

from modules.classifier import fetch_play, make_plan


class ClassifierTests(unittest.TestCase):
    def test_listing_must_match_package(self):
        template = '''<script type="application/ld+json">
        {"@type":"SoftwareApplication","url":"https://play.google.com/store/apps/details?id=%s",
         "applicationCategory":"TOOLS","name":"Example"}
        </script>'''
        with patch("modules.classifier.requests.get") as get:
            get.return_value = Mock(status_code=200, content=(template % "test.example").encode())
            self.assertEqual(fetch_play("test.example")["status"], "verified")
            self.assertEqual(fetch_play("test.different")["status"], "category_unavailable")

    def test_plan_reports_reused_and_emptied_folders(self):
        inventory = {
            "scanned_at": "2026-01-01T00:00:00+00:00",
            "apps": [
                {"package_name": "example.to_move", "folder": "舊資料夾"},
                {"package_name": "example.already_there", "folder": "工具"},
                {"package_name": "example.single", "folder": None},
                {"package_name": None, "folder": None},
            ],
            "folders": [{"name": "舊資料夾", "app_count": 1}, {"name": "工具", "app_count": 1}],
        }
        listings = {
            "example.to_move": {"status": "verified", "code": "TOOLS"},
            "example.already_there": {"status": "verified", "code": "TOOLS"},
        }
        config = {"overrides": {}, "minimum_new_folder_size": 2,
                  "inferences": {"example.single": {"code": "PHOTOGRAPHY", "reason": "相機"}}}
        plan = make_plan(inventory, listings, config)
        self.assertEqual(Counter(row["action"] for row in plan["apps"]),
                         {"移入既有資料夾": 1, "保留": 1, "保留原位（單一 App）": 1, "確認": 1})
        self.assertEqual([(f["move_out"], f["move_in"]) for f in plan["affected_folders"]],
                         [(1, 0), (0, 1)])
