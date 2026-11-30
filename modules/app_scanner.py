from datetime import datetime
import json

from modules.app_icon_capture import build_icon_cache
from modules.app_identity import inspect_version, match_version, package_versions
from modules.oneui_controller import OneUI, bounds, nodes, unique
from modules.package_metadata import launcher_metadata, resolve_icons


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def complete_inventory(root, snapshot, metadata, ui=None):
    rows = list(resolve_icons(snapshot, metadata))
    if ui:
        try:
            reconcile_identities(ui, snapshot, rows, metadata)
        except RuntimeError as exc:
            print(f"停止核對歧義圖示：{exc}", flush=True)
    path = root / "data" / "apps_inventory.json"
    inventory = {key: value for key, value in snapshot.items() if key != "icons"} | {
        "launcher_activity_count": len(metadata), "apps": rows,
    }
    write_json(path, inventory)
    identified = sum(bool(row["package_name"]) for row in rows)
    print(f"{identified}/{len(rows)} 個圖示已比對 Launcher Activity · {path}", flush=True)
    return inventory


def page_position(indicator):
    dots = nodes(indicator, "icon")
    selected = [i for i, dot in enumerate(dots, 1) if dot.get("selected") == "true"]
    if len(selected) != 1:
        raise RuntimeError("頁面指示器缺少唯一的目前頁碼")
    return selected[0], len(dots)


def drawer_position(tree):
    if not nodes(tree, "apps_screen") or nodes(tree, "folder_container"):
        return None
    indicator = unique(tree, "applist_page_indicator")
    if len(indicator) == 0 and len(nodes(tree, "cell_layout")) == 1:
        return 1, 1
    return page_position(indicator)


def drawer_grid(tree):
    left, _, right, _ = bounds(unique(tree, "apps_screen"))
    grids = []
    for grid in nodes(tree, "cell_layout"):
        start, _, end, _ = bounds(grid)
        if end - start > (right - left) * .7 and abs(start + end - left - right) < (right - left) * .15:
            grids.append(grid)
    if len(grids) != 1:
        raise RuntimeError("無法辨識目前的應用程式格線")
    return grids[0]


def go_to_page(ui, tree, target, count):
    def signature(snap, page):
        if drawer_position(snap) != (page, count):
            return None
        try:
            grid = drawer_grid(snap)
        except RuntimeError:
            return None
        return tuple((node.get("resource-id"), node.get("text"), node.get("bounds"))
                     for node in grid.iter("node")
                     if node.get("text") or node.get("resource-id", "").endswith("/cell_layout"))

    def arrived(page, old):
        previous = None

        def ready(snap):
            nonlocal previous
            new = signature(snap, page)
            stable = new is not None and new != old and new == previous
            previous = new
            return stable

        return ready

    current, _ = drawer_position(tree)
    if signature(tree, current) is None:
        tree = ui.wait(f"應用程式第 {current} 頁格線", arrived(current, None))
    if current != target:
        description = f"頁面 {target} 為 {count}。  按鈕"
        indicator = unique(tree, "applist_page_indicator")
        buttons = [node for node in indicator.iter("node")
                   if node.get("content-desc") == description and node.get("clickable") == "true"]
        if len(buttons) == 1:
            before = signature(tree, current)
            try:
                ui.click(buttons[0])
                return ui.wait(f"應用程式第 {target} 頁",
                               arrived(target, before), timeout=4)
            except RuntimeError:
                tree = ui.read()
                actual = drawer_position(tree)
                if not actual or actual[1] != count:
                    raise
                current = actual[0]
                if current == target:
                    return ui.wait(f"應用程式第 {target} 頁格線", arrived(target, None))
                if signature(tree, current) is None:
                    tree = ui.wait(f"應用程式第 {current} 頁格線", arrived(current, None))
    while current != target:
        direction = 1 if target > current else -1
        next_page = current + direction
        for attempt in range(2):
            before = signature(tree, current)
            ui.swipe_page(drawer_grid(tree), direction)
            try:
                tree = ui.wait(f"應用程式第 {next_page} 頁",
                               arrived(next_page, before), timeout=4)
                break
            except RuntimeError:
                tree = ui.read()
                if attempt == 1 or drawer_position(tree) != (current, count):
                    raise
        current = next_page
    return tree


def settled_icons(ui, name, scope, visible):
    previous = None

    def stable(tree):
        nonlocal previous
        if not visible(tree):
            previous = None
            return False
        grid = scope(tree)
        position = tuple((icon.get("content-desc"), icon.get("bounds"))
                         for icon in nodes(grid, "icon_container"))
        old, previous = previous, position
        return position == old

    return ui.wait(name, stable)


def reconcile_identities(ui, snapshot, rows, metadata):
    pending = [row for row in rows if not row["package_name"]]
    if not pending:
        return
    known = {(row["package_name"], row["launcher_activity"]) for row in rows if row["package_name"]}
    candidates = [entry for entry in metadata
                  if (entry["package_name"], entry["launcher_activity"]) not in known]
    versions = package_versions(ui.adb, {entry["package_name"] for entry in candidates})
    tree = ui.open_drawer()
    count = snapshot["drawer_pages"]
    for row in pending:
        page = row["drawer_page"]
        tree = go_to_page(ui, tree, page, count)
        grid = drawer_grid(tree)
        folder = row["folder"]
        if folder:
            folders = [node for node in nodes(grid, "folder_icon_container")
                       if unique(node, "folder_icon_view").get("text") == folder]
            if len(folders) != 1 or row["folder_page"] != 1:
                continue
            ui.click(folders[0])
            tree = settled_icons(ui, f"資料夾 {folder}",
                                 lambda snap: unique(snap, "open_folder_cell_layout"),
                                 lambda snap: len(nodes(snap, "folder_title")) == 1
                                 and unique(snap, "folder_title").get("text") == folder
                                 and len(nodes(snap, "open_folder_cell_layout")) == 1)
            grid = unique(tree, "open_folder_cell_layout")
        else:
            tree = settled_icons(ui, f"應用程式第 {page} 頁所在圖示", drawer_grid,
                                 lambda snap: drawer_position(snap) == (page, count))
            grid = drawer_grid(tree)
        icons = nodes(grid, "icon_container")
        if row["position"] > len(icons):
            raise RuntimeError("圖示位置與掃描結果不一致")
        version = inspect_version(ui, icons[row["position"] - 1], row["name"])
        if folder:
            returned = ui.wait(f"返回資料夾 {folder}", lambda snap: drawer_position(snap) == (page, count)
                               or (len(nodes(snap, "folder_title")) == 1
                                   and unique(snap, "folder_title").get("text") == folder))
            if nodes(returned, "folder_container"):
                ui.device.press("back")
        tree = ui.wait(f"返回應用程式第 {page} 頁", lambda snap: drawer_position(snap) == (page, count))
        match_version(row, version, candidates, versions)
        if row["package_name"]:
            print(f"版本比對：{row['name']} · {row['package_name']} · {version}", flush=True)


def read_apps(grid, page, folder=None, folder_page=None):
    return [
        {
            "name": unique(icon, "icon").attrib["text"],
            "description": icon.attrib["content-desc"],
            "drawer_page": page,
            "folder": folder,
            "folder_page": folder_page,
            "position": index,
        }
        for index, icon in enumerate(nodes(grid, "icon_container"), 1)
    ]


def folder_position(container):
    indicators = [
        node for node in container.iter("node")
        if "indicator" in node.get("resource-id", "") and
        any(dot.get("selected") == "true" for dot in nodes(node, "icon"))
    ]
    if len(indicators) > 1:
        raise RuntimeError("資料夾內出現多組頁面指示器")
    return page_position(indicators[0]) if indicators else (1, 1)


def active_folder_grid(tree):
    views = nodes(tree, "folder_fr_view")
    if len(views) != 1:
        return None
    left, _, right, _ = bounds(views[0])
    layouts = []
    for grid in nodes(views[0], "open_folder_cell_layout"):
        start, _, end, _ = bounds(grid)
        if min(right, end) - max(left, start) >= (right - left) * .85:
            layouts.append(grid)
    return layouts[0] if len(layouts) == 1 else None


def scan_folder(ui, page, index, folder_icon, include_screenshot=False):
    name = unique(folder_icon, "folder_icon_view").attrib["text"]
    ui.click(folder_icon)
    tree = ui.wait(f"開啟資料夾 {name}",
                   lambda snap: len(nodes(snap, "folder_title")) == 1 and
                   unique(snap, "folder_title").get("text") == name and
                   active_folder_grid(snap) is not None)
    folder = unique(tree, "folder_container")
    current, count = folder_position(folder)
    def navigate(target):
        viewport = unique(tree, "folder_fr_view")
        ui.swipe_page(viewport, target - current)
        return ui.wait(f"資料夾 {name} 第 {target} 頁",
                       lambda snap: len(nodes(snap, "folder_container")) == 1 and
                       folder_position(unique(snap, "folder_container")) == (target, count)
                       and active_folder_grid(snap) is not None)

    while current > 1:
        tree = navigate(current - 1)
        current -= 1
    apps = []
    for folder_page in range(1, count + 1):
        if folder_page > current:
            tree = navigate(folder_page)
            current = folder_page
        ui.save(tree, f"drawer-{page:02d}-folder-{index:02d}-{folder_page:02d}",
                png=include_screenshot)
        apps.extend(read_apps(active_folder_grid(tree), page, name, folder_page))
    ui.device.press("back")
    ui.wait(f"返回應用程式第 {page} 頁", lambda snap: (drawer_position(snap) or (0,))[0] == page)
    print(f"  {name} · {len(apps)} 個圖示 · {count} 頁", flush=True)
    return apps, {"name": name, "drawer_page": page, "position": index, "pages": count,
                  "app_count": len(apps)}


def scan_drawer(ui, include_folder_screenshots=False):
    timestamp = datetime.now().astimezone()
    tree = ui.open_drawer()
    _, count = drawer_position(tree)

    tree = go_to_page(ui, tree, 1, count)
    apps = []
    folders = []
    for page in range(1, count + 1):
        tree = go_to_page(ui, tree, page, count)
        print(f"應用程式第 {page}/{count} 頁", flush=True)
        ui.save(tree, f"drawer-{page:02d}", png=True)
        grid = drawer_grid(tree)
        apps.extend(read_apps(grid, page))
        for index, folder_icon in enumerate(nodes(grid, "folder_icon_container"), 1):
            members, folder = scan_folder(ui, page, index, folder_icon, include_folder_screenshots)
            apps.extend(members)
            folders.append(folder)
    if ui.adb.shell("cmd", "device_state", "state") != ui.fold:
        raise RuntimeError("掃描期間的裝置摺疊狀態不一致")
    return {"scanned_at": timestamp.isoformat(), "evidence": str(ui.evidence),
            "drawer_pages": count, "folders": folders, "icons": apps}


def scan(adb, root):
    timestamp = datetime.now().astimezone()
    ui = OneUI(adb, root / "screenshots" / "scan" / timestamp.strftime("%Y%m%d-%H%M%S"))
    snapshot = scan_drawer(ui, include_folder_screenshots=True)
    output = root / "data" / "drawer_snapshot.json"
    write_json(output, snapshot)
    print(f"{len(snapshot['icons'])} 個圖示，{len(snapshot['folders'])} 個資料夾 · {output}", flush=True)
    metadata = launcher_metadata(adb)
    write_json(root / "data" / "launcher_metadata.json", metadata)
    inventory = complete_inventory(root, snapshot, metadata, ui)
    print(f"已更新 {build_icon_cache(root, inventory, drawer_grid)} 個 App 圖示", flush=True)
