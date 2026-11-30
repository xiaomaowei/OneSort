from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shlex
import subprocess
from tempfile import TemporaryDirectory
import unicodedata
from zipfile import ZipFile

from modules.adb_manager import sdk_tool


def identity(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def field(block, key):
    found = re.search(rf"(?<!\S){key}=([^\s]+)", block)
    return found[1] if found else None


def launcher_metadata(adb, packages=None):
    user = adb.shell("cmd", "activity", "get-current-user")
    activity_dump = adb.shell("cmd", "package", "query-activities", "--user", user,
                              "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER")
    declared = re.match(r"(\d+) activities found:", activity_dump)
    systems = set(adb.shell("pm", "list", "packages", "-s", "--user", user).splitlines())
    apps = defaultdict(list)
    for block in re.split(r"(?m)^\s*Activity #\d+:\s*$", activity_dump)[1:]:
        activity, application = block.split("ApplicationInfo:", 1)
        package = field(activity, "packageName")
        source = field(application, "sourceDir")
        split_list = re.search(r"splitSourceDirs=\[(.*?)\]", application)
        feature = field(activity, "splitName")
        splits = split_list[1].split(", ") if split_list else []
        paths = [source] + [path for path in splits if "config.zh" in path or "i18n_zh" in path or
                            (feature and Path(path).name == f"split_{feature}.apk")]
        title = re.search(r"nonLocalizedLabel=(.*?) icon=", activity)
        if not title or title[1] == "null":
            title = re.search(r"nonLocalizedLabel=(.*?) icon=", application)
        resource = field(activity, "labelRes")
        if resource in (None, "0x0"):
            resource = field(application, "labelRes")
        apps[package].append({
            "package_name": package,
            "launcher_activity": field(activity, "name"),
            "android_category": int(field(application, "category") or -1),
            "system_app": f"package:{package}" in systems,
            "paths": paths,
            "label_resource": resource,
            "literal_label": title[1] if title and title[1] != "null" else None,
        })
    if not declared or sum(map(len, apps.values())) != int(declared[1]):
        raise RuntimeError("ADB Launcher Activity 輸出不完整")
    if packages is not None:
        apps = {package: rows for package, rows in apps.items() if package in packages}
    tool = sdk_tool("aapt2", "build-tools/*")
    with ThreadPoolExecutor(max_workers=4) as pool:
        inspected = list(pool.map(lambda entries: add_labels(adb, tool, entries), apps.values()))
    return [entry for group in inspected for entry in group]


def add_labels(adb, aapt, entries):
    wanted = {entry["label_resource"] for entry in entries} - {None, "0x0"}
    labels = defaultdict(set)
    if wanted:
        paths = dict.fromkeys(path for entry in entries for path in entry["paths"])
        for path in paths:
            try:
                for rid, language, label in resource_strings(adb, aapt, path, wanted):
                    labels[rid].add((language, label))
            except (subprocess.SubprocessError, OSError) as exc:
                print(f"套件標籤讀取失敗 {entries[0]['package_name']} · {type(exc).__name__}", flush=True)
    for entry in entries:
        entry["labels"] = sorted(labels[entry.pop("label_resource")])
        literal = entry.pop("literal_label")
        if literal:
            entry["labels"].append(("literal", literal))
        del entry["paths"]
    return entries


def resource_strings(adb, aapt, remote, wanted):
    with TemporaryDirectory() as temporary:
        apk = Path(temporary) / "resources.apk"
        with ZipFile(apk, "w") as archive:
            for member in ("AndroidManifest.xml", "resources.arsc"):
                raw = adb.device("exec-out", f"unzip -p {shlex.quote(remote)} {member}", timeout=45)
                if raw[:2] in (b"\x02\x00", b"\x03\x00"):
                    archive.writestr(member, raw)
                elif member == "resources.arsc":
                    return
        result = subprocess.run([aapt, "dump", "resources", str(apk)],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                encoding="utf-8", errors="replace", timeout=30, check=True)
    resource_id = None
    for line in result.stdout.splitlines():
        resource = re.match(r"    resource (0x[0-9a-f]+) ", line)
        if resource:
            resource_id = resource[1]
        elif resource_id in wanted:
            value = re.match(r'      \(([^)]*)\) "(.*)"$', line)
            if value and (not value[1] or value[1].startswith(("zh", "en", "b+zh"))):
                try:
                    label = json.loads('"' + value[2] + '"')
                except json.JSONDecodeError:
                    label = value[2]
                yield resource_id, value[1], label


def resolve_icons(snapshot, metadata):
    by_label = defaultdict(dict)
    for activity in metadata:
        for language, title in activity["labels"]:
            key = activity["package_name"], activity["launcher_activity"]
            by_label[identity(title)][key] = activity
    for icon in snapshot["icons"]:
        candidates = list(by_label[identity(icon["name"])].values())
        result = dict(icon)
        result["already_classified"] = bool(icon["folder"])
        for field_name in ("package_name", "launcher_activity", "android_category", "system_app"):
            result[field_name] = candidates[0][field_name] if len(candidates) == 1 else None
        result["identity_status"] = "matched_label" if len(candidates) == 1 else (
            "ambiguous_label" if candidates else "unmatched_label")
        if len(candidates) > 1:
            result["identity_candidates"] = [
                {key: candidate[key] for key in ("package_name", "launcher_activity")}
                for candidate in candidates
            ]
        yield result
