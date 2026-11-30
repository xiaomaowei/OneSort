from pathlib import Path
import re
from time import monotonic, sleep
import xml.etree.ElementTree as ET

import uiautomator2 as u2


LAUNCHER = "com.sec.android.app.launcher"


def nodes(tree, name):
    return tree.findall(f".//node[@resource-id='{LAUNCHER}:id/{name}']")


def unique(tree, name):
    matches = nodes(tree, name)
    if len(matches) != 1:
        raise RuntimeError(f"無法辨識唯一的 One UI 元件 {name}")
    return matches[0]


def bounds(node):
    values = tuple(map(int, re.findall(r"-?\d+", node.attrib["bounds"])))
    if len(values) != 4 or values[0] >= values[2] or values[1] >= values[3]:
        raise RuntimeError("One UI 元件範圍無效")
    return values


class OneUI:
    def __init__(self, adb, evidence):
        home = adb.shell("cmd", "package", "resolve-activity", "--brief",
                         "-a", "android.intent.action.MAIN", "-c", "android.intent.category.HOME")
        if not home.splitlines()[-1].startswith(LAUNCHER + "/"):
            raise RuntimeError("預設 Launcher 不符合 Samsung One UI Home")
        self.adb = adb
        self.evidence = Path(evidence)
        self.evidence.mkdir(parents=True, exist_ok=True)
        self.device = u2.connect_usb(adb.serial)
        self.geometry = self.device.window_size()
        self.fold = adb.shell("cmd", "device_state", "state")

    def read(self):
        if self.device.window_size() != self.geometry:
            raise RuntimeError("掃描時螢幕尺寸改變")
        return ET.fromstring(self.device.dump_hierarchy())

    def save(self, tree, name, png=False):
        ET.ElementTree(tree).write(self.evidence / f"{name}.xml", encoding="utf-8")
        if png:
            self.device.screenshot().save(self.evidence / f"{name}.png")

    def wait(self, description, predicate, timeout=7):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            tree = self.read()
            if predicate(tree):
                return tree
            sleep(0.15)
        self.save(tree, "error", png=True)
        raise RuntimeError(f"等候 One UI 狀態逾時：{description}")

    def open_drawer(self):
        self.adb.shell("input", "keyevent", "KEYCODE_WAKEUP")
        tree = self.read()
        if nodes(tree, "apps_picker_container"):
            self.dismiss_keyboard()
            tree = self.read()
            for _ in range(2):
                if not nodes(tree, "apps_picker_container"):
                    break
                before = len(nodes(tree, "search_src_text"))
                self.device.press("back")
                tree = self.wait("離開未提交的新增清單", lambda snap:
                                 not nodes(snap, "apps_picker_container")
                                 or len(nodes(snap, "search_src_text")) != before)
            if nodes(tree, "apps_picker_container"):
                raise RuntimeError("無法安全返回抽屜")
        if nodes(tree, "multi_select_create_folder"):
            raise RuntimeError("App Drawer 仍在多選模式，請先退出")
        if nodes(tree, "apps_screen"):
            if nodes(tree, "folder_container"):
                self.dismiss_keyboard()
                tree = self.read()
                if nodes(tree, "apps_screen") and nodes(tree, "folder_container"):
                    self.device.press("back")
                return self.wait("關閉抽屜資料夾", lambda snap: nodes(snap, "apps_screen")
                                 and not nodes(snap, "folder_container"))
            return tree
        if nodes(tree, "home_screen"):
            self.dismiss_keyboard()
        else:
            self.device.press("home")
        home = self.wait("One UI 主畫面", lambda tree: nodes(tree, "home_screen")
                         and nodes(tree, "hotseat_container") and not nodes(tree, "apps_screen"))
        left, top, right, bottom = bounds(unique(home, "home_screen"))
        x = (left + right) // 2
        height = bottom - top
        self.device.swipe(x, top + int(height * .83), x, top + int(height * .35), .34)
        return self.wait("應用程式畫面", lambda tree: nodes(tree, "apps_screen"))

    def dismiss_keyboard(self):
        def shown():
            return "mInputShown=true" in self.adb.shell("dumpsys input_method | grep mInputShown")

        if shown():
            self.device.press("back")
            self.wait("隱藏鍵盤", lambda tree: not shown())

    def click(self, node):
        rid = node.attrib["resource-id"]
        description = node.get("content-desc")
        selector = self.device(resourceId=rid, description=description)
        if selector.count == 1:
            selector.click(timeout=2)
            return
        self.click_bounds(node)

    def click_bounds(self, node, long_click=False):
        fresh = self.read()
        matches = [candidate for candidate in fresh.iter("node")
                   if all(candidate.get(key) == node.get(key)
                          for key in ("resource-id", "content-desc", "bounds", "clickable"))]
        if len(matches) != 1 or node.get("clickable") != "true":
            raise RuntimeError("點擊前無法確認唯一目標")
        left, top, right, bottom = bounds(matches[0])
        x, y = (left + right) // 2, (top + bottom) // 2
        if long_click:
            self.device.long_click(x, y, .65)
        else:
            self.device.click(x, y)

    def long_click(self, node):
        selector = self.device(resourceId=node.attrib["resource-id"], description=node.get("content-desc"))
        if selector.count == 1:
            selector.long_click(duration=.65, timeout=2)
        else:
            self.click_bounds(node, long_click=True)

    def swipe_page(self, viewport, direction):
        left, top, right, bottom = bounds(viewport)
        width = right - left
        y = (top + bottom) // 2
        start = left + int(width * .83)
        end = left + int(width * .17)
        if direction < 0:
            start, end = end, start
        self.device.swipe(start, y, end, y, .35)
