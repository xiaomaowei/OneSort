from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import unicodedata


def read_snapshot(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_snapshot(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def layout_rows(layout):
    rows = [app | {"folder": folder} for folder, apps in layout.get("folders", {}).items()
            for app in apps]
    rows.extend(app | {"folder": None} for app in layout.get("ungrouped_apps", []))
    return sorted(rows, key=lambda row: (row.get("package_name") or "", row["name"]))


def new_draft(layout):
    rows = layout_rows(layout)
    if not rows:
        raise RuntimeError("請先掃描手機，建立 App 清單。")
    return {"base": rows, "folders": sorted(layout.get("folders", {})),
            "assignments": {row["package_name"]: row["folder"] for row in rows if row["package_name"]}}


def edited(draft):
    base = {row["package_name"]: row["folder"] for row in draft["base"] if row["package_name"]}
    return draft["assignments"] != base or set(draft["folders"]) != {f for f in base.values() if f}


def folder_key(name):
    return unicodedata.normalize("NFKC", name).casefold()


def validate_name(name, names, previous=None):
    name = name.strip()
    if not name or any(character in name for character in "\r\n\t"):
        raise RuntimeError("請輸入單行資料夾名稱。")
    if name == "資料夾名稱":
        raise RuntimeError("請使用其他資料夾名稱。")
    if any(folder_key(name) == folder_key(other) for other in names if other != previous):
        raise RuntimeError("已有同名資料夾。")
    return name


def members_by_folder(assignments):
    groups = defaultdict(set)
    for package, folder in assignments.items():
        if folder:
            groups[folder].add(package)
    return groups


def simulate(assignments, step):
    for package in step["packages"]:
        assignments[package] = step["destination"]


def make_manual_plan(draft):
    base = draft["base"]
    packages = [row["package_name"] for row in base]
    if not packages or not all(packages) or len(packages) != len(set(packages)):
        raise RuntimeError("App 清單包含身分未核實或重複套件，請先重掃手機。")
    before = {row["package_name"]: row["folder"] for row in base}
    expected = dict(draft["assignments"])
    if set(expected) != set(before) or any(name and name not in draft["folders"] for name in expected.values()):
        raise RuntimeError("草稿與 App 清單不一致。")
    if len({folder_key(name) for name in draft["folders"]}) != len(draft["folders"]):
        raise RuntimeError("草稿內有同名資料夾。")
    for folder in draft["folders"]:
        validate_name(folder, draft["folders"], previous=folder)
    grouped = members_by_folder(expected)
    singletons = {name: next(iter(apps)) for name, apps in grouped.items() if len(apps) == 1}
    empty = sorted(set(draft["folders"]) - set(grouped))
    for package in singletons.values():
        expected[package] = None
    final_groups = members_by_folder(expected)
    existing_groups = members_by_folder(before)
    working = dict(before)
    steps = []

    def add(kind, source, destination, apps):
        step = {"kind": kind, "source": source, "destination": destination, "packages": sorted(apps)}
        steps.append(step)
        simulate(working, step)

    for source, apps in sorted(existing_groups.items()):
        if source in final_groups:
            continue
        candidates = [name for name, target_apps in final_groups.items()
                      if name not in existing_groups and apps == target_apps]
        if candidates:
            add("rename", source, candidates[0], apps)
    for source, apps in sorted(members_by_folder(working).items()):
        if not apps <= final_groups.get(source, set()):
            add("release", source, None, apps)
    by_package = {row["package_name"]: row for row in base}
    used_names = Counter(row["name"] for row in base)
    for destination, apps in sorted(final_groups.items()):
        current = members_by_folder(working).get(destination, set())
        incoming = apps - current
        if not current:
            available = Counter(by_package[pkg]["name"] for pkg, folder in working.items() if folder is None)
            selected = sorted(incoming, key=lambda pkg: (available[by_package[pkg]["name"]] != 1, pkg))[:2]
            add("create", None, destination, selected)
            incoming -= set(selected)
        if incoming:
            add("add", None, destination, incoming)
    if working != expected:
        raise RuntimeError("無法為草稿建立完整同步步驟。")
    moves = [{"package_name": pkg, "name": by_package[pkg]["name"], "before": before[pkg],
              "after": expected[pkg]} for pkg in before if before[pkg] != expected[pkg]]
    return {"base": base, "target": expected, "moves": moves, "steps": steps,
            "singletons": singletons, "empty": empty,
            "duplicates": sorted(name for name, count in used_names.items() if count > 1)}


def preview_text(plan):
    lines = [f"{len(plan['moves'])} 個 App 變更　·　{len(plan['steps'])} 個手機操作", ""]
    by_package = {row["package_name"]: row["name"] for row in plan["base"]}
    for folder, package in sorted(plan["singletons"].items()):
        lines.append(f"「{folder}」只有 {by_package[package]}，同步後會留在抽屜。")
    for folder in plan["empty"]:
        lines.append(f"「{folder}」沒有 App，手機不會建立空資料夾。")
    actions = {"rename": "改名", "release": "解散資料夾並移回抽屜",
               "create": "建立資料夾", "add": "加入資料夾"}
    for step in plan["steps"]:
        source, destination = step["source"], step["destination"]
        label = f"{source} → {destination}" if source and destination else source or destination
        lines.append(f"{actions[step['kind']]}　{label}（{len(step['packages'])} 個 App）")
    if plan["moves"]:
        lines.extend(["", "App 搬移明細", ""])
        lines.extend(f"{row['name']}　{row['before'] or '抽屜'} → {row['after'] or '抽屜'}"
                     for row in plan["moves"])
    elif not plan["singletons"] and not plan["empty"]:
        lines.append("草稿與目前的手機紀錄一致。")
    return "\n".join(lines)


def plan_digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def draft_path(root: Path):
    return root / "data" / "manual_draft.json"
