from collections import Counter, defaultdict
from datetime import datetime

from modules.app_icons import icon_path
from modules.app_icon_capture import build_icon_cache
from modules.app_identity import package_versions
from modules.app_scanner import drawer_grid, reconcile_identities, scan_drawer
from modules.bulk import write_layout
from modules.manual_plan import draft_path, layout_rows, new_draft, read_snapshot, save_snapshot, simulate
from modules.manual_sync import app_version_at, close_confirmed_folder_menu, installed_launcher_packages
from modules.oneui_controller import OneUI
from modules.package_metadata import launcher_metadata, resolve_icons


def recognize_apps(ui, snapshot, reference):
    names = Counter(row["name"] for row in reference)
    packages = {row["package_name"] for row in reference if row.get("package_name")}
    if (len(packages) != len(reference) or names != Counter(row["name"] for row in snapshot["icons"])
            or packages != installed_launcher_packages(ui.adb)):
        metadata = launcher_metadata(ui.adb)
        rows = list(resolve_icons(snapshot, metadata))
        reconcile_identities(ui, snapshot, rows, metadata)
        if not all(row["package_name"] for row in rows) or len({row["package_name"] for row in rows}) != len(rows):
            raise RuntimeError("手機的 App 變更後有套件尚未核實，已保留原草稿與 Checkpoint。")
        return rows

    known = defaultdict(list)
    for row in reference:
        known[row["name"]].append(row["package_name"])
    duplicates = {package for group in known.values() if len(group) > 1 for package in group}
    versions = package_versions(ui.adb, duplicates)
    rows = []
    for app in snapshot["icons"]:
        group = known[app["name"]]
        if len(group) == 1:
            package = group[0]
        else:
            version = app_version_at(ui, snapshot, app)
            matches = [package for package in group if versions.get(package) == version]
            if not version or len(matches) != 1:
                raise RuntimeError(f"無法確認同名 App 的位置：{app['name']}")
            package = matches[0]
        rows.append(app | {"package_name": package})
    if len({row["package_name"] for row in rows}) != len(rows):
        raise RuntimeError("兩個實機圖示對應到同一套件。")
    return rows


def rebase_phone_draft(fresh, old_draft, checkpoint):
    phone = {row["package_name"]: row["folder"] for row in fresh["base"]}
    names = {row["package_name"]: row["name"] for row in fresh["base"]}
    if checkpoint.get("status") == "running":
        cursor = dict(checkpoint["mapping"])
        desired = checkpoint["plan"]["target"]
        pending = checkpoint.get("pending")
        if pending and all(package in phone for package in pending["packages"]):
            applied = dict(cursor)
            simulate(applied, pending)
            # A final picker operation can apply to only some of its selected Apps.
            for package in pending["packages"]:
                if phone[package] == applied[package]:
                    cursor[package] = applied[package]
    else:
        cursor = {row["package_name"]: row["folder"] for row in old_draft.get("base", [])}
        desired = old_draft.get("assignments", {})

    assignments = dict(phone)
    conflicts = []
    for package, wanted in desired.items():
        if package not in phone or package not in cursor:
            continue
        previous = cursor[package]
        latest = phone[package]
        if latest == previous:
            assignments[package] = wanted
        elif wanted != previous and wanted != latest:
            conflicts.append({"package_name": package, "name": names[package],
                              "phone": latest, "old_draft": wanted})

    old_base_folders = {row["folder"] for row in old_draft.get("base", []) if row["folder"]}
    old_assigned_folders = set(old_draft.get("assignments", {}).values())
    empty_draft_folders = set(old_draft.get("folders", [])) - old_base_folders - old_assigned_folders
    folders = sorted(set(fresh["folders"]) | {name for name in assignments.values() if name} | empty_draft_folders)
    return fresh | {"folders": folders, "assignments": assignments}, conflicts


def import_from_phone(adb, root, snapshot=None):
    data = root / "data"
    draft_file = draft_path(root)
    checkpoint_file = data / "manual_checkpoint.json"
    layout_file = data / "folder_layout.json"
    previous = {path: read_snapshot(path) for path in (draft_file, checkpoint_file, layout_file)}
    old_draft, checkpoint = previous[draft_file], previous[checkpoint_file]
    if checkpoint.get("status") == "running" and checkpoint["serial"] != adb.serial:
        raise RuntimeError("中斷紀錄屬於另一台手機。")
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    ui = OneUI(adb, root / "screenshots" / "phone-import" / timestamp)
    if snapshot is None:
        close_confirmed_folder_menu(ui)
        snapshot = scan_drawer(ui, include_folder_screenshots=True)
    reference = layout_rows(previous[layout_file]) or read_snapshot(data / "apps_inventory.json").get("apps", [])
    if checkpoint.get("status") == "running":
        reference = checkpoint["plan"]["base"]
    rows = recognize_apps(ui, snapshot, reference)
    if any(read_snapshot(path) != before for path, before in previous.items()):
        raise RuntimeError("掃描期間本機草稿或 Checkpoint 已更新，請重新執行。")

    folders = defaultdict(list)
    loose = []
    for row in rows:
        app = {key: row[key] for key in ("name", "package_name")}
        if row["folder"]:
            folders[row["folder"]].append(app)
        else:
            loose.append(app)
    fresh = new_draft({"folders": folders, "ungrouped_apps": loose})
    rebased, conflicts = rebase_phone_draft(fresh, old_draft, checkpoint)
    backup = data / "recovery" / f"phone-import-{timestamp}.json"
    if old_draft or checkpoint:
        save_snapshot(backup, {path.name: value for path, value in previous.items()} |
                      {"conflicts": conflicts, "phone_snapshot_evidence": snapshot["evidence"]})

    write_layout(root, rows, "已從手機更新", snapshot["evidence"])
    save_snapshot(draft_file, rebased)
    if checkpoint.get("status") == "running":
        save_snapshot(checkpoint_file, checkpoint | {"status": "superseded", "recovery_backup": str(backup)})
    if any(not (path := icon_path(root, row["package_name"])) or not path.is_file() for row in rows):
        build_icon_cache(root, snapshot | {"apps": rows}, drawer_grid)

    remaining = sum(rebased["assignments"][row["package_name"]] != row["folder"] for row in fresh["base"])
    print(f"已從手機更新 · {len(rows)} 個 App · {len(folders)} 個資料夾", flush=True)
    print(f"待確認的草稿搬移：{remaining} 個 App", flush=True)
    if conflicts:
        print("以下 App 同時在兩邊變更，已採用手機配置："
              + "、".join(conflict["name"] for conflict in conflicts), flush=True)
    if backup.exists():
        print(f"原草稿與 Checkpoint 備份 · {backup}", flush=True)
