from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from urllib.parse import parse_qs, urlencode, urlparse

from lxml import html
import requests

from modules.app_scanner import write_json


PLAY = "https://play.google.com/store/apps/details"
TAXONOMY = "https://support.google.com/googleplay/android-developer/answer/9859673?hl=zh-Hant"
CATEGORIES = {
    "ART_AND_DESIGN": "藝術與設計", "AUTO_AND_VEHICLES": "汽車與車輛",
    "BEAUTY": "美容", "BOOKS_AND_REFERENCE": "圖書與參考資源", "BUSINESS": "商業",
    "COMICS": "漫畫", "COMMUNICATION": "通訊", "DATING": "交友", "EDUCATION": "教育",
    "ENTERTAINMENT": "娛樂", "EVENTS": "活動", "FINANCE": "財經", "FOOD_AND_DRINK": "飲食",
    "HEALTH_AND_FITNESS": "健康與健身", "HOUSE_AND_HOME": "居家生活",
    "LIBRARIES_AND_DEMO": "程式庫與試用程式", "LIFESTYLE": "生活品味",
    "MAPS_AND_NAVIGATION": "地圖和導航", "MEDICAL": "醫療", "MUSIC_AND_AUDIO": "音樂與音訊",
    "NEWS_AND_MAGAZINES": "新聞與雜誌", "PARENTING": "親子教養", "PERSONALIZATION": "個人化",
    "PHOTOGRAPHY": "攝影", "PRODUCTIVITY": "效率提升", "SHOPPING": "購物",
    "SOCIAL": "社交", "SPORTS": "運動", "TOOLS": "工具", "TRAVEL_AND_LOCAL": "旅遊與地方資訊",
    "VIDEO_PLAYERS": "影片播放器和編輯器", "WEATHER": "天氣", "GAME": "遊戲",
}
GAME_CATEGORIES = {
    "ACTION": "動作", "ADVENTURE": "冒險", "ARCADE": "街機", "BOARD": "桌遊",
    "CARD": "紙牌", "CASINO": "博奕", "CASUAL": "休閒", "EDUCATIONAL": "教育",
    "MUSIC": "音樂", "PUZZLE": "解謎", "RACING": "賽車", "ROLE_PLAYING": "角色扮演",
    "SIMULATION": "模擬", "SPORTS": "體育競技", "STRATEGY": "策略", "TRIVIA": "益智",
    "WORD": "文字",
}
CATEGORIES.update({f"GAME_{code}": f"遊戲／{name}" for code, name in GAME_CATEGORIES.items()})
SOURCE_TEXT = {"play": "Google Play", "inferred": "推定", "override": "自訂", "pending": "待確認"}


def fetch_play(package):
    url = PLAY + "?" + urlencode({"id": package, "hl": "zh_TW", "gl": "TW"})
    result = {"url": url, "checked_at": datetime.now().astimezone().isoformat()}
    for attempt in range(2):
        try:
            response = requests.get(url, timeout=(5, 12))
            if response.status_code == 404:
                return result | {"status": "not_listed"}
            if response.status_code == 429:
                return result | {"status": "http_429"}
            if response.status_code != 200:
                status = f"http_{response.status_code}"
                if attempt == 0 and response.status_code >= 500:
                    continue
                return result | {"status": status}
            document = html.fromstring(response.content, parser=html.HTMLParser(encoding="utf-8"))
            for script in document.xpath('//script[@type="application/ld+json"]/text()'):
                item = json.loads(script)
                if not isinstance(item, dict) or item.get("@type") != "SoftwareApplication":
                    continue
                page = urlparse(item.get("url", ""))
                category = item.get("applicationCategory")
                if page.hostname == "play.google.com" and parse_qs(page.query).get("id") == [package]:
                    return result | {"status": "verified" if category in CATEGORIES else "unknown_category",
                                     "code": category, "store_title": item.get("name")}
            return result | {"status": "category_unavailable"}
        except (requests.RequestException, ValueError) as error:
            if attempt == 1:
                return result | {"status": type(error).__name__}


def lookup_categories(root, packages, refresh):
    path = root / "data" / "play_cache.json"
    cached = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    pending = sorted(package for package in packages if package and
                     (refresh or cached.get(package, {}).get("status") not in ("verified", "not_listed")))
    if pending:
        print(f"核對 {len(pending)} 個 Google Play 台灣商店頁面", flush=True)
        with ThreadPoolExecutor(max_workers=6) as pool:
            cached.update(zip(pending, pool.map(fetch_play, pending)))
        write_json(path, cached)
    return cached


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def make_plan(inventory, listings, config):
    results = []
    for icon in inventory["apps"]:
        package = icon["package_name"]
        play = listings.get(package, {})
        code = play.get("code")
        override = config["overrides"].get(package)
        inference = config["inferences"].get(package)
        if override:
            name, source, reason = override, "override", "使用者指定"
        elif play.get("status") == "verified":
            name, source, reason = CATEGORIES[code], "play", None
        elif inference:
            name, source, reason = CATEGORIES[inference["code"]], "inferred", inference["reason"]
        else:
            name, source, reason = None, "pending", "套件或商店類別尚未核實"
        results.append(icon | {"play": play, "category": name,
                               "category_source": source, "reason": reason})
    class_counts = Counter(row["category"] for row in results if row["category"])
    folder_counts = Counter(folder["name"] for folder in inventory["folders"])
    for row in results:
        target = row["category"]
        if not target or folder_counts[target] > 1:
            action = "確認"
        elif row["folder"] == target:
            action = "保留"
        elif not folder_counts[target] and class_counts[target] < config["minimum_new_folder_size"]:
            action = "保留原位（單一 App）"
        elif folder_counts[target]:
            action = "移入既有資料夾"
        else:
            action = "移入新資料夾"
        row["action"] = action
    outgoing = Counter(row["folder"] for row in results if row["folder"]
                       and row["action"].startswith("移入"))
    incoming = Counter(row["category"] for row in results if row["action"] == "移入既有資料夾")
    affected_folders = [
        folder | {"move_out": outgoing[folder["name"]], "move_in": incoming[folder["name"]]}
        for folder in inventory["folders"] if outgoing[folder["name"]] or incoming[folder["name"]]
    ]
    return {"taxonomy_url": TAXONOMY, "inventory_scanned_at": inventory["scanned_at"],
            "generated_at": datetime.now().astimezone().isoformat(), "apps": results,
            "affected_folders": affected_folders}


def format_preview(plan):
    groups = defaultdict(list)
    for row in plan["apps"]:
        groups[row["category"] or "待確認"].append(row)
    counts = Counter(SOURCE_TEXT[row["category_source"]] for row in plan["apps"])
    lines = [
        "# OneSort Google Play 分類預覽", "",
        f"共 {len(plan['apps'])} 個圖示。"
        + "、".join(f"{name} {count}" for name, count in counts.items()) + "。", "",
        "資料夾搬移方案供確認。只有一個 App 的新分類預設保留原位。", "",
    ]
    if plan["affected_folders"]:
        lines.extend(["## 既有資料夾影響", ""])
        for folder in plan["affected_folders"]:
            emptied = " · 預計移出全部成員" if (
                folder["app_count"] == folder["move_out"] and not folder["move_in"]) else ""
            lines.append(f"- {folder['name']} · 原有 {folder['app_count']} · "
                         f"移出 {folder['move_out']} · 移入 {folder['move_in']}{emptied}")
        lines.append("")
    for name, entries in sorted(groups.items(), key=lambda item: (item[0] == "待確認", item[0])):
        lines.extend([f"## {name}（{len(entries)}）", ""])
        for row in entries:
            source = SOURCE_TEXT[row["category_source"]]
            if source == "Google Play":
                source = f"[Google Play]({row['play']['url']})"
            package = f"`{row['package_name']}`" if row["package_name"] else "套件待核實"
            reason = f" · {row['reason']}" if row["reason"] else ""
            lines.append(f"- {row['name']} · {package} · 原位置 {row['folder'] or '抽屜散置'}"
                         f" · {row['action']} · {source}{reason}")
        lines.append("")
    return "\n".join(lines)


def classify(root, refresh=False):
    inventory = load_json(root / "data" / "apps_inventory.json")
    config = load_json(root / "config.json")
    local_inferences = root / "data" / "inferences.json"
    if local_inferences.exists():
        config["inferences"].update(load_json(local_inferences))
    listings = lookup_categories(root, {row["package_name"] for row in inventory["apps"]}, refresh)
    plan = make_plan(inventory, listings, config)
    write_json(root / "data" / "app_categories.json", plan)
    preview = root / "data" / "classification_preview.md"
    preview.write_text(format_preview(plan), encoding="utf-8")
    print(preview)
