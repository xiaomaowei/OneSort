from collections import Counter
from datetime import datetime

from modules.app_identity import inspect_version, package_versions
from modules.app_scanner import drawer_grid, drawer_position, folder_position, go_to_page, scan_drawer, settled_icons
from modules.bulk import write_layout
from modules.bulk_ui import catalog, create_from_seed, open_folder, read_members, select_in_picker
from modules.folder_manager import folder_members, rename_folder
from modules.manual_plan import (draft_path, edited, layout_rows, make_manual_plan, new_draft,
                                 preview_text, read_snapshot, save_snapshot, simulate)
from modules.oneui_controller import LAUNCHER, OneUI, nodes, unique
from modules.verifier import drawer_layout


def current_plan(root):
    cached = read_snapshot(root / "data" / "folder_layout.json")
    draft = read_snapshot(draft_path(root))
    if not draft or not edited(draft):
        draft = new_draft(cached)
    if draft["base"] != layout_rows(cached):
        raise RuntimeError("草稿建立後手機紀錄已變動。請先核對草稿或以新紀錄重新開始。")
    return make_manual_plan(draft)


def positions(plan):
    return {row["package_name"]: row["folder"] for row in plan["base"]}


def observed_rows(plan, mapping):
    return [row | {"folder": mapping[row["package_name"]]} for row in plan["base"]]


def expected_layout(plan, mapping):
    apps = Counter((row["folder"], row["name"]) for row in observed_rows(plan, mapping))
    folders = Counter({folder: 1 for folder in mapping.values() if folder})
    return apps, folders


def one_folder(plan, mapping, name):
    return Counter(row["name"] for row in observed_rows(plan, mapping) if row["folder"] == name)


def installed_launcher_packages(adb):
    user = adb.shell("cmd", "activity", "get-current-user")
    activities = adb.shell("cmd", "package", "query-activities", "--components", "--user", user,
                           "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER")
    return {line.split("/", 1)[0] for line in activities.splitlines() if "/" in line}


def check_installations(adb, plan):
    if not set(positions(plan)) <= installed_launcher_packages(adb):
        raise RuntimeError("手機已安裝的 App 與草稿不同，請重新掃描。")


def folder_page(ui, tree, target):
    current, count = folder_position(unique(tree, "folder_container"))
    if not 1 <= target <= count:
        raise RuntimeError("資料夾頁碼已變更。")
    while current != target:
        step = 1 if target > current else -1
        current += step
        ui.swipe_page(unique(tree, "folder_fr_view"), step)
        tree = ui.wait(f"資料夾第 {current} 頁", lambda snap: folder_members(snap) is not None
                       and folder_position(unique(snap, "folder_container")) == (current, count))
    return tree


def app_version_at(ui, live, item):
    name, page, folder = item["name"], item["drawer_page"], item["folder"]
    if folder:
        tree = open_folder(ui, folder, page, live["drawer_pages"])
        tree = folder_page(ui, tree, item["folder_page"])
        scope = lambda snap: unique(snap, "open_folder_cell_layout")
        visible = lambda snap: folder_members(snap) is not None
    else:
        tree = go_to_page(ui, ui.open_drawer(), page, live["drawer_pages"])
        scope = drawer_grid
        visible = lambda snap: drawer_position(snap) == (page, live["drawer_pages"])
    tree = settled_icons(ui, f"核對 {name} 的位置", scope, visible)
    icons = nodes(scope(tree), "icon_container")
    index = item["position"] - 1
    if not 0 <= index < len(icons) or unique(icons[index], "icon").get("text") != name:
        raise RuntimeError(f"同名圖示位置已改變：{name}")
    return inspect_version(ui, icons[index], name)


def check_duplicates(ui, plan, mapping, live):
    touched_packages = {package for step in plan["steps"] for package in step["packages"]}
    touched_names = {row["name"] for row in plan["base"] if row["package_name"] in touched_packages}
    touched_names &= set(plan["duplicates"])
    if not touched_names:
        return
    rows = [row for row in observed_rows(plan, mapping) if row["name"] in touched_names]
    versions = package_versions(ui.adb, {row["package_name"] for row in rows})
    for name in sorted(touched_names):
        targets = [row for row in rows if row["name"] == name]
        if len({versions.get(row["package_name"]) for row in targets}) != len(targets) or any(
            row["package_name"] not in versions for row in targets
        ):
            raise RuntimeError(f"同名 App 無法用套件版本區別：{name}")
        expected = Counter((row["folder"], versions[row["package_name"]]) for row in targets)
        actual = Counter()
        for item in (row for row in live["icons"] if row["name"] == name):
            actual[(item["folder"], app_version_at(ui, live, item))] += 1
        if actual != expected:
            raise RuntimeError(f"同名 App 的實機套件位置不符：{name}")


def close_confirmed_folder_menu(ui):
    tree = ui.read()
    if nodes(tree, "apps_screen") and nodes(tree, "global_option_item") and not nodes(tree, "folder_container"):
        ui.device.press("back")
        ui.wait("關閉資料夾選單", lambda snap: drawer_position(snap) and not nodes(snap, "global_option_item"))


def loose_seeds(ui, plan, mapping, apps, loose, pages):
    resolved = {}
    for name in {app["name"] for app in apps}:
        occurrences = loose.get(name, [])
        candidates = [row for row in plan["base"] if row["name"] == name
                      and mapping[row["package_name"]] is None]
        if not occurrences or len(occurrences) != len(candidates):
            raise RuntimeError(f"種子圖示的抽屜位置與紀錄不同：{name}")
        if len(occurrences) == 1:
            resolved[candidates[0]["package_name"]] = (candidates[0], occurrences[0])
            continue
        versions = package_versions(ui.adb, {row["package_name"] for row in candidates})
        if len(versions) != len(candidates) or len(versions) != len(set(versions.values())):
            raise RuntimeError(f"無法區別同名種子 App：{name}")
        by_version = {versions[row["package_name"]]: row for row in candidates}
        for page in sorted(set(occurrences)):
            def visit():
                go_to_page(ui, ui.open_drawer(), page, pages)
                return settled_icons(ui, f"辨識 {name}", drawer_grid,
                                     lambda snap: drawer_position(snap) == (page, pages))

            tree = visit()
            count = occurrences.count(page)
            for occurrence in range(count):
                matches = [(index, node) for index, node in enumerate(
                    nodes(drawer_grid(tree), "icon_container"), 1) if unique(node, "icon").get("text") == name]
                if len(matches) != count:
                    raise RuntimeError(f"同名種子圖示位置已變更：{name}")
                index, node = matches[occurrence]
                version = inspect_version(ui, node, name)
                app = by_version.pop(version, None)
                if not app:
                    raise RuntimeError(f"種子 App 的版本無法確認：{name}")
                resolved[app["package_name"]] = (app | {"selection_position": index}, page)
                if occurrence + 1 < count:
                    tree = visit()
    return [resolved[row["package_name"]] for row in apps]


def release_folder(ui, name, page, pages, expected):
    actual, tree = read_members(ui, open_folder(ui, name, page, pages))
    if actual != expected:
        raise RuntimeError(f"「{name}」的成員已改變。")
    tree = go_to_page(ui, ui.open_drawer(), page, pages)
    matches = [node for node in nodes(drawer_grid(tree), "folder_icon_container")
               if unique(node, "folder_icon_view").get("text") == name]
    if len(matches) != 1:
        raise RuntimeError(f"找不到唯一資料夾：{name}")
    ui.long_click(matches[0])
    menu = ui.wait("抽屜資料夾選單", lambda snap: drawer_position(snap) and nodes(snap, "global_option_item"))
    ui.save(menu, "release-menu", png=True)
    operations = [node for node in nodes(menu, "global_option_item")
                  if node.get("content-desc", "").replace(" ", "") in
                  {"刪除資料夾,按鈕", "刪除,按鈕", "移除資料夾,按鈕", "刪除資料夾、按鈕", "刪除、按鈕"}
                  and node.get("clickable") == "true"]
    if len(operations) != 1:
        raise RuntimeError("這個 One UI 畫面未提供可核對的資料夾解散選項。")
    ui.click(operations[0])

    def confirmation_or_drawer(snap):
        dialogs = snap.findall(".//node[@resource-id='android:id/button1']")
        return bool(dialogs) or (drawer_position(snap) and not nodes(snap, "global_option_item"))

    next_state = ui.wait("確認資料夾解散", confirmation_or_drawer)
    buttons = next_state.findall(".//node[@resource-id='android:id/button1']")
    if buttons:
        dialog_text = " ".join(node.get("text", "") for node in next_state.iter("node")
                               if node.get("package") == LAUNCHER)
        if len(buttons) != 1 or not any(title in dialog_text for title in ("刪除資料夾", "移除資料夾")):
            raise RuntimeError("無法確認對話框只會解散資料夾。")
        if buttons[0].get("text") not in ("刪除", "移除", "確定"):
            raise RuntimeError("資料夾對話框確認按鈕無法辨識。")
        ui.click(buttons[0])
        ui.wait("返回抽屜", lambda snap: drawer_position(snap)
                and not snap.findall(".//node[@resource-id='android:id/button1']"))


def perform_step(ui, plan, mapping, step, fingerprints):
    kind, source, destination = step["kind"], step["source"], step["destination"]
    apps = [row for row in plan["base"] if row["package_name"] in step["packages"]]
    folders, loose, pages = catalog(ui)
    required = source if kind in ("release", "rename") else destination if kind == "add" else None
    if required and required not in folders:
        raise RuntimeError(f"實機找不到預期的資料夾：{required}")
    if kind == "release":
        release_folder(ui, source, folders[source], pages, one_folder(plan, mapping, source))
        actual_folders, actual_loose, _ = catalog(ui)
        prior = one_folder(plan, mapping, None)
        expected = prior + Counter(row["name"] for row in apps)
        if source in actual_folders or Counter({name: len(matches) for name, matches in actual_loose.items()}) != expected:
            raise RuntimeError(f"解散後的抽屜與預期不同：{source}")
        return
    if kind == "rename":
        if destination in folders:
            raise RuntimeError(f"實機已有同名資料夾：{destination}")
        tree = open_folder(ui, source, folders[source], pages)
        members, tree = read_members(ui, tree)
        if members != one_folder(plan, mapping, source):
            raise RuntimeError(f"實機資料夾內容已改變：{source}")
        tree = folder_page(ui, tree, 1)
        tree = rename_folder(ui, tree, destination, list(folder_members(tree).elements()))
    elif kind == "create":
        if destination in folders:
            raise RuntimeError(f"實機已有同名資料夾：{destination}")
        seeds = loose_seeds(ui, plan, mapping, apps, loose, pages)
        tree = create_from_seed(ui, seeds, pages, None, lambda: None)
        tree = rename_folder(ui, tree, destination, [row["name"] for row in apps])
    else:
        tree = open_folder(ui, destination, folders[destination], pages)
        members, tree = read_members(ui, tree)
        if members != one_folder(plan, mapping, destination):
            raise RuntimeError(f"實機資料夾成員已改變：{destination}")
        button = select_in_picker(ui, tree, apps, fingerprints)
        ui.click(button)
        tree = ui.wait(f"返回 {destination}", lambda snap: len(nodes(snap, "folder_title")) == 1
                       and unique(snap, "folder_title").get("text") == destination
                       and folder_members(snap) is not None)
    expected = Counter(row["name"] for row in apps) + one_folder(plan, mapping, destination)
    members, tree = read_members(ui, tree)
    if members != expected:
        raise RuntimeError(f"同步後無法驗證資料夾成員：{destination}")
    ui.save(tree, f"verified-{ui.evidence.name}", png=True)


def sync_manual(adb, root, approved_plan=None, resume=False):
    data = root / "data"
    checkpoint = data / "manual_checkpoint.json"
    state = read_snapshot(checkpoint)
    evidence = root / "screenshots" / "manual" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    ui = OneUI(adb, evidence / "preflight")
    fingerprints = read_snapshot(data / "picker_identities.json")
    if resume:
        if not state or state["status"] != "running" or state["serial"] != adb.serial:
            raise RuntimeError("目前裝置沒有可接續的手動同步。")
        plan = state["plan"]
        loaded = ui.read()
        pending = state.get("pending")
        if pending and pending["kind"] == "create" and folder_members(loaded) is not None:
            placeholder = unique(loaded, "folder_title").get("text")
            names = [row["name"] for row in plan["base"] if row["package_name"] in pending["packages"]]
            if placeholder == "資料夾名稱" and folder_members(loaded) == Counter(names):
                rename_folder(ui, loaded, pending["destination"], names)
        close_confirmed_folder_menu(ui)
        live = scan_drawer(ui)
        if pending:
            after_step = dict(state["mapping"])
            simulate(after_step, pending)
            if drawer_layout(live) == expected_layout(plan, after_step):
                state["mapping"] = after_step
                state["next"] += 1
                state["pending"] = None
                save_snapshot(checkpoint, state)
        if drawer_layout(live) != expected_layout(plan, state["mapping"]):
            raise RuntimeError("實機與同步中斷前的紀錄不符，請使用「從手機更新」後重新預覽。")
    else:
        if state and state["status"] == "running":
            raise RuntimeError("手動同步尚未驗證完成，請先接續。")
        plan = current_plan(root)
        if approved_plan is not None and plan != approved_plan:
            raise RuntimeError("草稿已變更，請重新確認同步預覽。")
        missing = [row["name"] for row in plan["base"]
                   if row["name"] in plan["duplicates"] and row["package_name"] not in fingerprints
                   and any(step["kind"] == "add" and row["package_name"] in step["packages"]
                           for step in plan["steps"])]
        if missing:
            raise RuntimeError("新增清單缺少同名 App 的圖示身分資料：" + "、".join(sorted(set(missing))))
        check_installations(adb, plan)
        live = scan_drawer(ui)
        mapping = positions(plan)
        if drawer_layout(live) != expected_layout(plan, mapping):
            raise RuntimeError("手機布局與草稿的起點不同，請使用「從手機更新」後重新預覽。")
        check_duplicates(ui, plan, mapping, live)
        state = {"serial": adb.serial, "status": "running", "next": 0, "pending": None,
                 "mapping": mapping, "plan": plan}
        save_snapshot(checkpoint, state)
    for index in range(state["next"], len(plan["steps"])):
        step = plan["steps"][index]
        print(f"[{index + 1}/{len(plan['steps'])}] {step['source'] or '抽屜'} → "
              f"{step['destination'] or '抽屜'}", flush=True)
        state["pending"] = step
        save_snapshot(checkpoint, state)
        work = OneUI(adb, evidence / f"step-{index + 1:02d}")
        perform_step(work, plan, state["mapping"], step, fingerprints)
        simulate(state["mapping"], step)
        state.update(next=index + 1, pending=None)
        save_snapshot(checkpoint, state)
    after_ui = OneUI(adb, evidence / "after")
    after = scan_drawer(after_ui)
    if drawer_layout(after) != expected_layout(plan, plan["target"]):
        raise RuntimeError("最後重掃與已確認的手動分類不符。")
    check_installations(adb, plan)
    check_duplicates(after_ui, plan, plan["target"], after)
    write_layout(root, observed_rows(plan, plan["target"]), "手動分類已同步", after["evidence"])
    save_snapshot(draft_path(root), new_draft(read_snapshot(data / "folder_layout.json")))
    state.update(status="verified", evidence=after["evidence"])
    save_snapshot(checkpoint, state)
    print(f"同步完成 · {len(plan['base'])} 個 App · {len(after['folders'])} 個資料夾", flush=True)
