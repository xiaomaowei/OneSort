import unittest

from modules.manual_plan import make_manual_plan, new_draft, preview_text, simulate


def app(label, suffix=None):
    return {"name": label, "package_name": f"example.{suffix or label.lower()}"}


class ManualPlanTests(unittest.TestCase):
    def test_new_folder_and_singleton_policy(self):
        a, b, c = map(app, "ABC")
        draft = new_draft({"folders": {}, "ungrouped_apps": [a, b, c]})
        draft["folders"] = ["工作", "暫存"]
        draft["assignments"] = {"example.a": "工作", "example.b": "工作", "example.c": "暫存"}
        plan = make_manual_plan(draft)
        self.assertEqual([step["kind"] for step in plan["steps"]], ["create"])
        self.assertIsNone(plan["target"]["example.c"])
        self.assertIn("暫存", preview_text(plan))

    def test_changed_source_releases_and_destination_receives(self):
        a, b, c, d, e, f = map(app, "ABCDEF")
        draft = new_draft({"folders": {"來源": [a, b], "目的": [c, d], "保留": [e, f]},
                           "ungrouped_apps": []})
        draft["assignments"]["example.a"] = None
        draft["assignments"]["example.b"] = "目的"
        plan = make_manual_plan(draft)
        self.assertEqual([step["kind"] for step in plan["steps"]], ["release", "add"])
        self.assertFalse(any(step["source"] == "保留" for step in plan["steps"]))
        mapping = {row["package_name"]: row["folder"] for row in plan["base"]}
        for step in plan["steps"]:
            simulate(mapping, step)
        self.assertEqual(mapping, plan["target"])

    def test_rename_keeps_members_and_uses_one_action(self):
        draft = new_draft({"folders": {"舊資料夾": [app("A"), app("B")]}})
        draft["folders"] = ["新資料夾"]
        draft["assignments"] = dict.fromkeys(draft["assignments"], "新資料夾")
        plan = make_manual_plan(draft)
        self.assertEqual([step["kind"] for step in plan["steps"]], ["rename"])
        self.assertEqual(plan["steps"][0]["source"], "舊資料夾")

    def test_same_label_seeds_keep_distinct_package_names(self):
        draft = new_draft({"folders": {}, "ungrouped_apps": [app("A", "one"), app("A", "two")]})
        draft["folders"] = ["應用"]
        draft["assignments"] = dict.fromkeys(draft["assignments"], "應用")
        plan = make_manual_plan(draft)
        self.assertEqual(plan["steps"][0]["packages"], ["example.one", "example.two"])

    def test_preserves_existing_destination_for_additions(self):
        draft = new_draft({"folders": {"工作": [app("A"), app("B")]}, "ungrouped_apps": [app("C")]})
        draft["assignments"]["example.c"] = "工作"
        plan = make_manual_plan(draft)
        self.assertEqual([step["kind"] for step in plan["steps"]], ["add"])
