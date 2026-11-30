import base64
from collections import Counter
import math
import re

from modules.app_scanner import (drawer_grid, drawer_position, folder_position,
                                 go_to_page, settled_icons)
from modules.folder_manager import folder_members
from modules.oneui_controller import LAUNCHER, bounds, nodes, unique


def catalog(ui):
    tree = ui.open_drawer()
    _, count = drawer_position(tree)
    folders = {}
    loose = {}
    for page in range(1, count + 1):
        tree = go_to_page(ui, tree, page, count)
        grid = drawer_grid(tree)
        for node in nodes(grid, "folder_icon_container"):
            name = unique(node, "folder_icon_view").attrib["text"]
            if name in folders:
                raise RuntimeError(f"抽屜有同名資料夾：{name}")
            folders[name] = page
        for node in nodes(grid, "icon_container"):
            loose.setdefault(unique(node, "icon").attrib["text"], []).append(page)
    return folders, loose, count


def open_folder(ui, name, page, pages):
    def matches_on(tree):
        return [node for node in nodes(drawer_grid(tree), "folder_icon_container")
                if unique(node, "folder_icon_view").get("text") == name]

    tree = go_to_page(ui, ui.open_drawer(), page, pages)
    matches = matches_on(tree)
    if not matches:
        found, _, count = catalog(ui)
        if name in found:
            tree = go_to_page(ui, ui.open_drawer(), found[name], count)
            matches = matches_on(tree)
    if len(matches) != 1:
        raise RuntimeError(f"無法辨識唯一資料夾：{name}")
    ui.click(matches[0])
    return ui.wait(f"開啟 {name}", lambda snap: len(nodes(snap, "folder_title")) == 1
                   and unique(snap, "folder_title").get("text") == name
                   and folder_members(snap) is not None)


def read_members(ui, tree):
    current, count = folder_position(unique(tree, "folder_container"))
    result = Counter()

    def navigate(target):
        ui.swipe_page(unique(tree, "folder_fr_view"), target - current)
        return ui.wait(f"資料夾第 {target} 頁", lambda snap: folder_members(snap) is not None
                       and folder_position(unique(snap, "folder_container")) == (target, count))

    while current > 1:
        tree = navigate(current - 1)
        current -= 1
    for page in range(1, count + 1):
        if page > current:
            tree = navigate(page)
            current = page
        result.update(folder_members(tree))
    return result, tree


def clickable(tree, rid, label):
    button = unique(tree, rid)
    if button.get("text") != label or button.get("enabled") != "true" or button.get("clickable") != "true":
        raise RuntimeError(f"{label}按鈕未就緒")
    return button


def picker_rows(tree, label):
    parents = {child: parent for parent in tree.iter() for child in parent}
    matches = []
    for node in nodes(tree, "title"):
        if node.get("text") != label:
            continue
        while node in parents:
            node = parents[node]
            if node.get("clickable") == "true" and len(nodes(node, "left_frame")) == 1:
                matches.append(node)
                break
    return sorted(matches, key=lambda node: bounds(node)[1])


def thumbnail(image, row):
    icon = unique(row, "icon")
    left, top, right, bottom = bounds(icon)
    return image.crop((left, top, right, bottom)).convert("RGB").resize((12, 12)).tobytes()


def picker_target(ui, tree, app, fingerprints):
    matches = picker_rows(tree, app["name"])
    reference = fingerprints.get(app["package_name"])
    if reference:
        expected = base64.b64decode(reference)
        screen = ui.device.screenshot()

        def difference(row):
            pixels = thumbnail(screen, row)
            return math.sqrt(sum((a - b) ** 2 for a, b in zip(expected, pixels, strict=True)) / len(expected))

        matches = [row for row in matches if difference(row) < 15]
    if len(matches) != 1:
        raise RuntimeError(f"新增清單無法確認唯一圖示：{app['name']}")
    return matches[0]


def picker_count(tree):
    chosen = [int(match[1]) for n in tree.iter("node")
              if (match := re.fullmatch(r"已選擇 (\d+) 個", n.get("text", "")))]
    return chosen[0] if len(chosen) == 1 else 0


def select_in_picker(ui, tree, apps, fingerprints):
    ui.click(unique(tree, "add_apps"))
    previous = None

    def stable_search(tree):
        nonlocal previous
        icons = nodes(tree, "searchIcon")
        if len(icons) != 1 or len(nodes(tree, "doneButton")) != 1 or picker_count(tree):
            return False
        current = bounds(icons[0])
        matched = previous == current
        previous = current
        return matched

    for attempt in range(2):
        picker = ui.wait("資料夾新增清單", stable_search)
        ui.click(unique(picker, "searchIcon"))
        try:
            ui.wait("新增清單搜尋欄", lambda s: len(nodes(s, "search_src_text")) == 1, timeout=3)
            break
        except RuntimeError:
            if attempt == 1 or not nodes(ui.read(), "searchIcon"):
                raise
    field = ui.device(resourceId=f"{LAUNCHER}:id/search_src_text")
    for index, app in enumerate(apps, 1):
        label = app["name"]
        field.set_text(label, timeout=3)
        result = ui.wait(f"搜尋 {label}", lambda s: bool(picker_rows(s, label))
                         and len(nodes(s, "search_src_text")) == 1
                         and unique(s, "search_src_text").get("text") == label)
        row = picker_target(ui, result, app, fingerprints)
        if unique(row, "left_frame").get("checked") != "false":
            raise RuntimeError(f"新增清單已有未預期的勾選：{label}")
        fresh = ui.read()
        confirmed = picker_target(ui, fresh, app, fingerprints)
        if bounds(row) != bounds(confirmed):
            raise RuntimeError(f"勾選前清單位置改變：{label}")
        for attempt in range(2):
            checkbox = unique(confirmed, "left_frame")
            if checkbox.get("checked") != "false":
                raise RuntimeError(f"勾選狀態已非未選取：{label}")
            left, top, right, bottom = bounds(checkbox)
            ui.device.click((left + right) // 2, (top + bottom) // 2)
            try:
                ui.wait(f"勾選 {label}", lambda s: picker_count(s) == index and any(
                    unique(row, "left_frame").get("checked") == "true" for row in picker_rows(s, label)),
                    timeout=3)
                break
            except RuntimeError:
                if attempt == 1 or picker_count(ui.read()) != index - 1:
                    raise
                ui.dismiss_keyboard()
                confirmed = picker_target(ui, ui.read(), app, fingerprints)
    ui.dismiss_keyboard()
    end = ui.wait("確認新增清單數量", lambda s: picker_count(s) == len(apps)
                  and len(nodes(s, "doneButton")) == 1)
    return clickable(end, "doneButton", "完成")


def create_from_seed(ui, members, pages, source, remember):
    names = Counter(app["name"] for app, _ in members)
    (first, page), (second, other_page) = members
    if source:
        tree = open_folder(ui, source, page, pages)
        scope = lambda snap: unique(snap, "open_folder_cell_layout")
        present = lambda snap: folder_members(snap) is not None
    else:
        tree = go_to_page(ui, ui.open_drawer(), page, pages)
        scope = drawer_grid
        present = lambda snap: drawer_position(snap) == (page, pages)
    tree = settled_icons(ui, "種子圖示", scope, present)

    def item(tree, app, suffix=None):
        label = app["name"]
        matches = [(position, icon) for position, icon in enumerate(nodes(scope(tree), "icon_container"), 1)
                   if (not app.get("selection_position") or app["selection_position"] == position)
                   and unique(icon, "icon").get("text") == label
                   and (suffix is None or icon.get("content-desc", "").endswith(suffix))]
        if len(matches) != 1:
            raise RuntimeError(f"種子圖示無法唯一辨識：{label}")
        return matches[0]

    def selected(tree):
        return {
            (index, unique(n, "icon").attrib["text"])
            for index, n in enumerate(nodes(scope(tree), "icon_container"), 1)
            if n.get("content-desc", "").endswith("、 已選擇")
        }

    def choose(tree):
        return [n for n in nodes(tree, "global_option_item")
                if n.get("content-desc") == "選擇, 按鈕"]

    first_position, first_icon = item(tree, first)
    first_key = (first_position, first["name"])
    ui.long_click(first_icon)
    menu = ui.wait("種子長按選單", lambda s: len(choose(s)) == 1)
    ui.click(choose(menu)[0])
    tree = ui.wait("第一個種子已選取", lambda s: nodes(s, "multi_select_panel")
                   and selected(s) == {first_key})
    if other_page != page:
        tree = go_to_page(ui, tree, other_page, pages)
        if selected(tree):
            raise RuntimeError("第二頁已有未預期的多選項目")
    second_position, second_icon = item(tree, second, "、 未選擇")
    second_key = (second_position, second["name"])
    ui.click(second_icon)
    expected = {first_key, second_key} if other_page == page else {second_key}
    tree = ui.wait("第二個種子已選取", lambda s: nodes(s, "multi_select_panel")
                   and selected(s) == expected)
    if other_page != page:
        tree = go_to_page(ui, tree, page, pages)
        if selected(tree) != {first_key}:
            raise RuntimeError("換頁後第一個種子未保留")
    button = unique(tree, "multi_select_create_folder_button")
    if "變暗" in unique(button, "multi_select_create_folder").get("content-desc", "") or (
        button.get("clickable") != "true" or button.get("enabled") != "true"
    ):
        raise RuntimeError("建立資料夾按鈕未啟用")
    remember()
    ui.click(button)
    return ui.wait("種子資料夾已開啟", lambda s: folder_members(s) == names
                   and not nodes(s, "multi_select_panel"))
