from collections import Counter


def drawer_layout(snapshot):
    apps = Counter((row["folder"], row["name"]) for row in snapshot["icons"])
    folders = Counter(folder["name"] for folder in snapshot["folders"])
    return apps, folders


def verify_new_folder(before, after, category, targets):
    expected_apps, expected_folders = drawer_layout(before)
    for target in targets:
        if expected_apps[(None, target)] != 1:
            raise RuntimeError(f"基準缺少唯一的散置 App：{target}")
        del expected_apps[(None, target)]
        expected_apps[(category, target)] += 1
    expected_folders[category] += 1
    actual_apps, actual_folders = drawer_layout(after)
    if actual_folders != expected_folders or actual_apps != expected_apps:
        raise RuntimeError("整理前後的圖示或資料夾差異超出單一分類計畫")
