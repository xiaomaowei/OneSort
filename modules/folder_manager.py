from collections import Counter
from datetime import datetime

from modules.app_scanner import (drawer_grid, drawer_position, go_to_page,
                                 scan_drawer, settled_icons, write_json)
from modules.classifier import load_json
from modules.oneui_controller import LAUNCHER, OneUI, nodes, unique
from modules.verifier import drawer_layout, verify_new_folder


def pilot_plan(root, category):
    plan = load_json(root / "data" / "app_categories.json")
    inventory = load_json(root / "data" / "apps_inventory.json")
    if plan["inventory_scanned_at"] != inventory["scanned_at"]:
        raise RuntimeError("分類預覽與 App 清單版本不同，請重新產生預覽")
    targets = [row for row in plan["apps"] if row["category"] == category]
    if not 2 <= len(targets) <= 3 or any(not row["package_name"] for row in targets):
        raise RuntimeError("單一分類測試需要 2 至 3 個套件身分已核實的 App")
    if any(row["folder"] not in (None, category) for row in targets):
        raise RuntimeError("此實機流程目前限同頁散置 App 建立新資料夾")
    if len({row["name"] for row in targets}) != len(targets):
        raise RuntimeError("測試 App 名稱重複，無法安全選取")
    return targets


def click_select(ui, tree, names):
    grid = drawer_grid(tree)
    icons = {unique(icon, "icon").attrib["text"]: icon for icon in nodes(grid, "icon_container")}
    if not set(names) <= icons.keys():
        raise RuntimeError("目標圖示不在目前抽屜頁面")
    ui.long_click(icons[names[0]])

    def select_action(tree):
        return [node for node in nodes(tree, "global_option_item")
                if node.get("content-desc") == "選擇, 按鈕" and node.get("clickable") == "true"]

    menu = ui.wait("App 長按選單", lambda snap: len(select_action(snap)) == 1)
    ui.click(select_action(menu)[0])
    selected = {names[0]}
    tree = ui.wait("已選第一個 App", lambda snap: selection(snap) == selected)
    for name in names[1:]:
        matches = [icon for icon in nodes(drawer_grid(tree), "icon_container")
                   if unique(icon, "icon").get("text") == name
                   and icon.get("content-desc", "").endswith("、 未選擇")]
        if len(matches) != 1:
            raise RuntimeError(f"無法確認未選取的唯一目標：{name}")
        ui.click(matches[0])
        selected.add(name)
        tree = ui.wait(f"已選取 {name}", lambda snap: selection(snap) == selected)
    button = unique(tree, "multi_select_create_folder_button")
    label = unique(button, "multi_select_create_folder")
    if label.get("text") != "建立資料夾" or "變暗" in label.get("content-desc", "") or (
        button.get("enabled") != "true" or button.get("clickable") != "true"
    ):
        raise RuntimeError("建立資料夾按鈕未就緒")
    ui.save(tree, "selected", png=True)
    return button


def selection(tree):
    if not nodes(tree, "multi_select_create_folder") or nodes(tree, "folder_container"):
        return None
    grid = drawer_grid(tree)
    selected = [unique(icon, "icon").attrib["text"] for icon in nodes(grid, "icon_container")
                if icon.get("content-desc", "").endswith("、 已選擇")]
    if len(selected) != len(set(selected)):
        raise RuntimeError("多選出現重複名稱")
    return set(selected)


def folder_members(tree):
    grids = nodes(tree, "open_folder_cell_layout")
    if len(grids) != 1 or not nodes(tree, "folder_container") or not nodes(tree, "apps_screen"):
        return None
    return Counter(unique(icon, "icon").attrib["text"] for icon in nodes(grids[0], "icon_container"))


def rename_folder(ui, tree, category, names):
    title = unique(tree, "folder_title")
    if title.get("class") != "android.widget.EditText" or folder_members(tree) != Counter(names):
        raise RuntimeError("新資料夾內容或名稱輸入欄無法核對")
    resource_id = f"{LAUNCHER}:id/folder_title"
    field = ui.device(resourceId=resource_id)
    if field.count != 1:
        raise RuntimeError("找不到唯一名稱輸入欄")
    field.click(timeout=2)
    ui.wait("資料夾欄位獲得焦點",
            lambda snap: len(nodes(snap, "folder_title")) == 1
            and unique(snap, "folder_title").get("focused") == "true"
            and folder_members(snap) == Counter(names))
    field.set_text(category, timeout=2)
    ui.wait("繁體中文名稱已輸入",
            lambda snap: len(nodes(snap, "folder_title")) == 1
            and unique(snap, "folder_title").get("text") == category)
    ui.device.press("enter")
    ui.dismiss_keyboard()
    return ui.wait("繁體中文資料夾名稱已提交",
                   lambda snap: len(nodes(snap, "folder_title")) == 1
                   and unique(snap, "folder_title").get("text") == category
                   and folder_members(snap) == Counter(names))


def apply_pilot(adb, root, category, targets):
    names = [row["name"] for row in targets]
    checkpoint = root / "data" / "checkpoint.json"
    previous = load_json(checkpoint) if checkpoint.exists() else None
    if previous and previous["state"] != "verified":
        raise RuntimeError(f"上一次操作仍待驗證，請先核對 {checkpoint}")
    evidence = root / "screenshots" / "apply" / datetime.now().strftime("%Y%m%d-%H%M%S")
    ui = OneUI(adb, evidence / "before")
    before = scan_drawer(ui)
    apps, folders = drawer_layout(before)
    if folders[category]:
        actual = Counter({name: count for (folder, name), count in apps.items() if folder == category})
        if folders[category] == 1 and actual == Counter(names) and all(
            sum(count for (folder, name), count in apps.items() if name == target) == 1
            for target in names
        ):
            print(f"已存在且內容相同：{category}（{len(names)} 個 App）")
            return
        raise RuntimeError("同名資料夾已存在，內容與單一分類計畫不同")
    if previous and previous["serial"] == adb.serial and previous["category"] == category:
        raise RuntimeError("已驗證的資料夾目前不在抽屜，請先核對手機現況")
    live_targets = [row for row in before["icons"] if row["name"] in names]
    if Counter(row["name"] for row in live_targets) != Counter(names) or any(
        row["folder"] for row in live_targets
    ):
        raise RuntimeError("目標必須唯一且仍散置在抽屜")
    pages = {row["drawer_page"] for row in live_targets}
    if len(pages) != 1:
        raise RuntimeError("此實機流程目前限同頁散置 App 建立新資料夾")
    page = pages.pop()
    page_count = before["drawer_pages"]
    tree = go_to_page(ui, ui.open_drawer(), page, page_count)
    tree = settled_icons(ui, "建立前圖示位置", drawer_grid,
                         lambda snap: drawer_position(snap) == (page, page_count))
    button = click_select(ui, tree, names)
    record = {"state": "create_started", "category": category, "targets": targets,
              "serial": adb.serial, "before": before, "evidence": str(evidence)}
    write_json(checkpoint, record)
    print(f"實機建立 {category} · {len(names)} 個 App", flush=True)
    ui.click(button)
    new_folder = ui.wait("新資料夾已開啟", lambda snap: folder_members(snap) == Counter(names))
    ui.save(new_folder, "folder-created", png=True)
    record["state"] = "folder_created"
    write_json(checkpoint, record)
    complete_pilot(adb, root, record, ui, new_folder)


def complete_pilot(adb, root, record, ui, tree):
    category = record["category"]
    names = [row["name"] for row in record["targets"]]
    renamed = rename_folder(ui, tree, category, names)
    ui.save(renamed, "folder-renamed", png=True)
    record["state"] = "renamed"
    checkpoint = root / "data" / "checkpoint.json"
    write_json(checkpoint, record)
    verify_pilot(adb, root, ui.evidence.parent / "after")


def verify_pilot(adb, root, evidence=None):
    checkpoint = root / "data" / "checkpoint.json"
    record = load_json(checkpoint)
    if adb.serial != record["serial"]:
        raise RuntimeError("目前裝置與 Checkpoint 不同")
    if evidence is None:
        evidence = root / "screenshots" / "verify" / datetime.now().strftime("%Y%m%d-%H%M%S")
    after_ui = OneUI(adb, evidence)
    after = scan_drawer(after_ui)
    category = record["category"]
    names = [row["name"] for row in record["targets"]]
    verify_new_folder(record["before"], after, category, names)
    record["state"] = "verified"
    record["after"] = after
    write_json(checkpoint, record)
    print(f"驗證完成：{category} · {len(names)} 個 App · {after_ui.evidence}")
