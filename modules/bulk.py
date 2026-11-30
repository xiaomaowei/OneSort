from collections import Counter, defaultdict
from datetime import datetime
from itertools import combinations

from modules.app_identity import inspect_version, package_versions
from modules.app_scanner import folder_position, scan_drawer, write_json
from modules.bulk_ui import catalog, create_from_seed, open_folder, read_members, select_in_picker
from modules.classifier import load_json
from modules.folder_manager import folder_members, rename_folder
from modules.oneui_controller import OneUI, nodes, unique
from modules.verifier import drawer_layout


def target_of(row):
    return row["category"] if row["action"].startswith("移入") else row["folder"]


def matches_completed_plan(state, plan):
    adjusted = {item["package_name"]: item["folder"] for item in state.get("launcher_adjustments", [])}
    current = {(row["package_name"], row["name"], row["target"]) for row in state["rows"]}
    requested = set()
    for row in plan["apps"]:
        package = row["package_name"]
        target = target_of(row)
        if package in adjusted and adjusted[package] == target:
            target = None
        requested.add((package, row["name"], target))
    return current == requested


def live_rows(plan, live):
    actual, folders = drawer_layout(live)
    if Counter(row["name"] for row in plan["apps"]) != Counter(row["name"] for row in live["icons"]):
        raise RuntimeError("實機 App 清單與核准的預覽不同")
    rows = []
    for app in plan["apps"]:
        folder, target = app["folder"], target_of(app)
        if not actual[(folder, app["name"])]:
            folder = target
        if not actual[(folder, app["name"])]:
            raise RuntimeError(f"未能比對實機原位置：{app['name']}")
        actual[(folder, app["name"])] -= 1
        rows.append({"name": app["name"], "package_name": app["package_name"], "folder": folder,
                     "target": target, "category": app["category"]})
    if {row["folder"] for row in rows if row["folder"]} != set(folders):
        raise RuntimeError("實機資料夾與可辨識成員不一致")
    return rows


def write_layout(root, rows, status, evidence, verified_categories=None, launcher_adjustments=None):
    folders = defaultdict(list)
    loose = []
    for row in rows:
        app = {k: row[k] for k in ("name", "package_name")}
        if row["folder"]:
            folders[row["folder"]].append(app)
        else:
            loose.append(app)
    write_json(root / "data" / "folder_layout.json", {
        "recorded_at": datetime.now().astimezone().isoformat(),
        "status": status, "evidence": str(evidence),
        "verified_categories": verified_categories or [],
        "launcher_adjustments": launcher_adjustments or [],
        "app_count": len(rows), "folder_count": len(folders),
        "folders": dict(sorted(folders.items())), "ungrouped_apps": loose,
    })


def show_layout(root):
    snapshot = load_json(root / "data" / "folder_layout.json")
    print(f"{snapshot['recorded_at']} · {snapshot['status']} · "
          f"{snapshot['folder_count']} 個資料夾 · {snapshot['app_count']} 個 App")
    for event in snapshot.get("launcher_adjustments", []):
        print(f"{event['folder']} · {event['reason']} · {event['app']} 位於抽屜")
    for name, apps in snapshot["folders"].items():
        print(f"\n{name}（{len(apps)}）")
        for app in apps:
            print(f"  {app['name']} · {app['package_name'] or '套件未核實'}")
    print(f"\n散置（{len(snapshot['ungrouped_apps'])}）")
    for app in snapshot["ungrouped_apps"]:
        print(f"  {app['name']} · {app['package_name'] or '套件未核實'}")


def organize_order(rows, can_rename):
    groups = defaultdict(list)
    for row in rows:
        if row["target"] and row["target"] == row["category"]:
            groups[row["target"]].append(row)
    aliases = {}
    available = set(can_rename)
    priority = sorted(groups, key=lambda group: (sum(not a["folder"] for a in groups[group]), group))
    for group in priority:
        if any(row["folder"] == group for row in rows):
            continue
        candidates = Counter(row["folder"] for row in groups[group] if row["folder"] in available)
        if candidates:
            source = max(candidates, key=lambda name: (candidates[name], name))
            aliases[group] = source
            available.remove(source)
    return priority, aliases


def members_of(rows, folder):
    return Counter(row["name"] for row in rows if row["folder"] == folder)


def choose_seed(rows, group, catalog_data):
    folders, loose, _ = catalog_data
    targets = [row for row in rows if row["target"] == group]
    counts = Counter(row["name"] for row in rows)
    possible = [(row, loose[row["name"]][0]) for row in targets if not row["folder"]
                and len(loose.get(row["name"], [])) == 1 and counts[row["name"]] == 1]
    pairs = list(combinations(possible, 2))
    if pairs:
        pair = min(pairs, key=lambda pair: abs(pair[0][1] - pair[1][1]))
        return pair, None
    for source in sorted({row["folder"] for row in targets if row["folder"] in folders}):
        subset = [row for row in targets if row["folder"] == source and counts[row["name"]] == 1]
        if len(subset) >= 2:
            return [(row, folders[source]) for row in subset[:2]], source
    raise RuntimeError(f"無法取得兩個可安全選取的種子 App：{group}")


def current_members(ui, group, folders, pages):
    if group not in folders:
        return Counter(), None
    return read_members(ui, open_folder(ui, group, folders[group], pages))


def reconcile_singletons(state, live):
    rows = state["rows"]
    members, live_folders = drawer_layout(live)
    original_folders = {folder["name"]: folder["app_count"] for folder in state["before"]["folders"]}
    expected_groups = Counter(row["folder"] for row in rows)
    names = Counter(row["name"] for row in rows)
    for row in rows:
        folder, name = row["folder"], row["name"]
        if folder and expected_groups[folder] == 1 and original_folders.get(folder, 0) > 1 and (
            folder not in live_folders and names[name] == 1 and members[(None, name)] == 1
            and row["target"] == folder and row["category"] != folder
        ):
            state.setdefault("launcher_adjustments", []).append({
                "folder": folder, "app": name, "package_name": row["package_name"],
                "reason": "One UI 自動解散只剩一個 App 的舊資料夾",
            })
            row["folder"] = row["target"] = None


def verified_layout(ui, rows, path, state=None):
    live = scan_drawer(ui)
    if state is not None:
        reconcile_singletons(state, live)
    actual, folders = drawer_layout(live)
    expected = Counter((row["folder"], row["name"]) for row in rows)
    expected_folders = Counter({row["folder"]: 1 for row in rows if row["folder"]})
    if actual != expected or folders != expected_folders:
        missing, extra = expected - actual, actual - expected
        write_json(path, {"missing": [[list(key), n] for key, n in missing.items()],
                          "unexpected": [[list(key), n] for key, n in extra.items()],
                          "expected_folders": dict(expected_folders), "actual_folders": dict(folders)})
        raise RuntimeError(f"全量比對發現差異，已記錄於 {path}")
    return live


def verify_duplicate_apps(ui, live, rows):
    duplicate_names = {name for name, count in Counter(row["name"] for row in rows).items() if count > 1}
    targets = [row for row in rows if row["name"] in duplicate_names and row["folder"]]
    versions = package_versions(ui.adb, {row["package_name"] for row in targets})
    for target in targets:
        icon_rows = [row for row in live["icons"] if row["folder"] == target["folder"]
                     and row["name"] == target["name"]]
        folder = next(f for f in live["folders"] if f["name"] == target["folder"])
        if len(icon_rows) != 1:
            raise RuntimeError(f"無法核對同名圖示：{target['name']}")
        tree = open_folder(ui, folder["name"], folder["drawer_page"], live["drawer_pages"])
        current, count = folder_position_of(tree)
        wanted = icon_rows[0]["folder_page"]
        while current != wanted:
            step = 1 if wanted > current else -1
            ui.swipe_page(unique(tree, "folder_fr_view"), step)
            current += step
            tree = ui.wait("同名圖示所在資料夾頁", lambda snap: folder_members(snap) is not None
                           and folder_position_of(snap) == (current, count))
        grid = unique(tree, "open_folder_cell_layout")
        icon = next(n for n in nodes(grid, "icon_container")
                    if unique(n, "icon").get("text") == target["name"])
        if inspect_version(ui, icon, target["name"]) != versions[target["package_name"]]:
            raise RuntimeError(f"同名圖示套件版本不符：{target['name']} · {target['folder']}")
        print(f"同名圖示已驗證：{target['folder']} · {target['package_name']}", flush=True)


def folder_position_of(tree):
    return folder_position(unique(tree, "folder_container"))


def verify_bulk(adb, root):
    data = root / "data"
    state = load_json(data / "bulk_checkpoint.json")
    if state["serial"] != adb.serial or state["pending"] or set(state["order"]) != set(state["done"]):
        raise RuntimeError("全量整理尚未完成或目前裝置不同")
    evidence = root / "screenshots" / "verify" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    ui = OneUI(adb, evidence)
    live = verified_layout(ui, state["rows"], data / "bulk_diff.json")
    verify_duplicate_apps(ui, live, state["rows"])
    write_layout(root, state["rows"], "全量實機驗證", live["evidence"], state["done"],
                 state.get("launcher_adjustments"))
    print(f"已驗證 · {len(live['icons'])} 個 App · {len(live['folders'])} 個資料夾")


def apply_bulk(adb, root):
    data = root / "data"
    checkpoint = data / "bulk_checkpoint.json"
    plan = load_json(data / "app_categories.json")
    fingerprints_path = data / "picker_identities.json"
    fingerprints = load_json(fingerprints_path) if fingerprints_path.exists() else {}
    evidence = root / "screenshots" / "bulk" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    if checkpoint.exists():
        state = load_json(checkpoint)
        if state["serial"] != adb.serial:
            raise RuntimeError("全量 Checkpoint 與裝置不符")
        if state["status"] == "verified" and matches_completed_plan(state, plan):
            print("本機紀錄顯示此方案已完成。執行 layout 可查看上次驗證結果。", flush=True)
            return
        if state["approved_plan"] != plan["generated_at"]:
            raise RuntimeError("全量 Checkpoint 與裝置或已核准預覽不符")
        ui = OneUI(adb, evidence)
    else:
        ui = OneUI(adb, evidence)
        before_ui = OneUI(adb, evidence / "before")
        before = scan_drawer(before_ui)
        rows = live_rows(plan, before)
        renamed = [folder["name"] for folder in plan["affected_folders"]
                   if folder["move_out"] == folder["app_count"] and not folder["move_in"]]
        order, aliases = organize_order(rows, renamed)
        state = {"serial": adb.serial, "approved_plan": plan["generated_at"],
                 "rows": rows, "order": order, "aliases": aliases, "done": [], "pending": None,
                 "status": "running", "before": before}
        write_json(checkpoint, state)
        write_layout(root, rows, "完整抽屜基準", before["evidence"])
    rows = state["rows"]

    def remember(kind, group, apps, source, expected):
        state["pending"] = {"kind": kind, "group": group, "source": source,
                            "packages": [row["package_name"] for row in apps],
                            "members": dict(expected)}
        write_json(checkpoint, state)

    def commit(group, apps):
        for row in apps:
            row["folder"] = group
        state["pending"] = None
        write_json(checkpoint, state)
        write_layout(root, rows, "已核對完成的分類，等待全量比對", ui.evidence, state["done"])

    if state["pending"]:
        recover_pending(ui, state, rows, commit)
    for group in state["order"]:
        if group in state["done"]:
            continue
        expected_targets = [row for row in rows if row["target"] == group]
        print(f"處理 {group} · {len(expected_targets)} 個 App", flush=True)
        folders, loose, pages = catalog(ui)
        if group not in folders:
            source = state["aliases"].get(group)
            if source in folders:
                moving = [row for row in rows if row["folder"] == source]
                expected = Counter(row["name"] for row in moving)
                actual, tree = current_members(ui, source, folders, pages)
                if actual != expected or folder_members(tree) != expected:
                    raise RuntimeError(f"既有資料夾內容超出當前可核對的單頁範圍：{source}")
                remember("rename", group, moving, source, expected)
                tree = rename_folder(ui, tree, group, list(expected.elements()))
            else:
                seed, source = choose_seed(rows, group, (folders, loose, pages))
                moving = [row for row, _ in seed]
                expected = Counter(row["name"] for row in moving)
                tree = create_from_seed(ui, seed, pages, source,
                                        lambda: remember("create", group, moving, source, expected))
                tree = rename_folder(ui, tree, group, list(expected.elements()))
            ui.save(tree, f"folder-{len(state['done']):02d}-created", png=True)
            commit(group, moving)
            folders, loose, pages = catalog(ui)
        actual, tree = current_members(ui, group, folders, pages)
        if tree is None or actual != members_of(rows, group):
            raise RuntimeError(f"資料夾內容與 Checkpoint 不符：{group}")
        incoming = [row for row in expected_targets if row["folder"] != group]
        if incoming:
            print(f"  新增 {len(incoming)} 個 App", flush=True)
            button = select_in_picker(ui, tree, incoming, fingerprints)
            expected = actual + Counter(row["name"] for row in incoming)
            remember("add", group, incoming, None, expected)
            ui.click(button)
            tree = ui.wait(f"回到 {group}", lambda snap: len(nodes(snap, "folder_title")) == 1
                           and unique(snap, "folder_title").get("text") == group
                           and folder_members(snap) is not None)
            after, tree = read_members(ui, tree)
            if after != expected:
                ui.save(tree, "folder-members-mismatch", png=True)
                raise RuntimeError(f"{group} 新增後成員不符，預期 {sum(expected.values())}，讀到 {sum(after.values())}")
            commit(group, incoming)
        ui.save(tree, f"folder-{len(state['done']):02d}-verified", png=True)
        state["done"].append(group)
        write_json(checkpoint, state)
        write_layout(root, rows, "已核對完成的分類，等待全量比對", ui.evidence, state["done"])
        print(f"已驗證 {group} · {sum(members_of(rows, group).values())} 個成員", flush=True)
    outstanding = [row["name"] for row in rows if row["folder"] != row["target"]]
    if outstanding:
        raise RuntimeError(f"仍有 {len(outstanding)} 個 App 未達核准位置")
    after_ui = OneUI(adb, evidence / "after")
    live = verified_layout(after_ui, rows, data / "bulk_diff.json", state)
    verify_duplicate_apps(after_ui, live, rows)
    state["status"] = "verified"
    state["after"] = live
    write_json(checkpoint, state)
    write_layout(root, rows, "全量實機驗證", live["evidence"], state["done"],
                 state.get("launcher_adjustments"))
    print(f"全量驗證完成 · {len(live['icons'])} 個 App · {len(live['folders'])} 個資料夾", flush=True)


def recover_pending(ui, state, rows, commit):
    pending = state["pending"]
    group = pending["group"]
    expected = Counter(pending["members"])
    current = ui.read()
    if pending["kind"] == "create" and folder_members(current) == expected and (
        unique(current, "folder_title").get("text") == "資料夾名稱"
        and not nodes(current, "multi_select_panel")
    ):
        tree = rename_folder(ui, current, group, list(expected.elements()))
        ui.save(tree, "recovered-folder-name", png=True)
        selected = set(pending["packages"])
        commit(group, [row for row in rows if row["package_name"] in selected])
        return
    folders, _, pages = catalog(ui)
    actual, _ = current_members(ui, group, folders, pages)
    if actual == expected:
        selected = set(pending["packages"])
        commit(group, [row for row in rows if row["package_name"] in selected])
    elif pending["kind"] == "add" and actual == members_of(rows, group):
        commit(group, [])
    elif pending["kind"] == "rename" and group not in folders and pending["source"] in folders:
        commit(group, [])
    else:
        raise RuntimeError(f"無法確認中斷時是否已完成 {group}，請依 Checkpoint 核對")
