import re

from modules.oneui_controller import bounds, nodes, unique


SETTINGS = "com.android.settings"


def version_from_settings(tree):
    versions = {
        node.get("text", "").removeprefix("版本").strip()
        for node in tree.iter("node")
        if node.get("package") == SETTINGS and node.get("resource-id") == "android:id/summary"
        and node.get("text", "").startswith("版本")
    }
    return next(iter(versions)) if len(versions) == 1 else None


def inspect_version(ui, icon, name):
    if unique(icon, "icon").get("text") != name:
        raise RuntimeError("App 圖示位置與掃描結果不一致")
    ui.long_click(icon)
    menu = ui.wait(f"{name} 的應用程式選單", lambda tree: len(nodes(tree, "quickoption_side_button")) == 1)
    info = unique(menu, "quickoption_side_button")
    if info.get("content-desc") != "應用程式資訊":
        raise RuntimeError("長按選單缺少應用程式資訊")
    ui.click(info)
    details = ui.wait(f"{name} 的應用程式資訊",
                      lambda tree: any(node.get("resource-id") == f"{SETTINGS}:id/entity_header_title"
                                       and node.get("text") == name for node in tree.iter("node")))
    try:
        for _ in range(3):
            version = version_from_settings(details)
            if version:
                return version
            scroll = details.findall(f".//node[@resource-id='{SETTINGS}:id/recycler_view']")
            if len(scroll) != 1 or scroll[0].get("scrollable") != "true":
                break
            left, top, right, bottom = bounds(scroll[0])
            x = (left + right) // 2
            height = bottom - top
            before = settings_labels(details)
            ui.device.swipe(x, top + int(height * .81), x, top + int(height * .19), .35)
            details = ui.wait("應用程式資訊捲動", lambda tree: settings_labels(tree)
                              and settings_labels(tree) != before)
        return version_from_settings(details)
    finally:
        ui.device.press("back")


def settings_labels(tree):
    return tuple(node.attrib["text"] for node in tree.iter("node")
                 if node.get("package") == SETTINGS and node.get("text"))


def package_versions(adb, candidates):
    result = {}
    for package in sorted(candidates):
        dump = adb.shell("dumpsys", "package", package).split("Hidden system packages:", 1)[0]
        match = re.search(r"(?m)^\s*versionName=(.+)$", dump)
        if match:
            result[package] = match[1].strip()
    return result


def match_version(row, version, metadata, versions):
    if not version:
        return
    allowed = {(candidate["package_name"], candidate["launcher_activity"])
               for candidate in row.get("identity_candidates", [])}
    matches = [candidate for candidate in metadata
               if (not allowed or (candidate["package_name"], candidate["launcher_activity"]) in allowed)
               and versions.get(candidate["package_name"]) == version]
    if len(matches) == 1:
        candidate = matches[0]
        row.update({key: candidate[key] for key in ("package_name", "launcher_activity",
                                                    "android_category", "system_app")})
        row["identity_status"] = "matched_app_info_version"
        row["identity_version"] = version
