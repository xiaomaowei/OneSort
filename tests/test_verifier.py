import unittest

from modules.verifier import verify_new_folder


class VerifyNewFolderTests(unittest.TestCase):
    def setUp(self):
        self.before = {
            "icons": [{"folder": None, "name": "A"}, {"folder": None, "name": "B"},
                      {"folder": "既有", "name": "C"}],
            "folders": [{"name": "既有"}],
        }
        self.after = {
            "icons": [{"folder": "音樂與音訊", "name": "A"}, {"folder": "音樂與音訊", "name": "B"},
                      {"folder": "既有", "name": "C"}],
            "folders": [{"name": "既有"}, {"name": "音樂與音訊"}],
        }

    def test_expected_move_passes(self):
        verify_new_folder(self.before, self.after, "音樂與音訊", ["A", "B"])

    def test_moving_an_unrelated_app_fails(self):
        self.after["icons"][-1]["folder"] = None
        with self.assertRaises(RuntimeError):
            verify_new_folder(self.before, self.after, "音樂與音訊", ["A", "B"])

    def test_duplicate_folder_fails(self):
        self.after["folders"].append({"name": "音樂與音訊"})
        with self.assertRaises(RuntimeError):
            verify_new_folder(self.before, self.after, "音樂與音訊", ["A", "B"])
