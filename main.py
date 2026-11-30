import argparse
import json
from pathlib import Path
import subprocess
import sys

from modules.adb_manager import ADB
from modules.app_scanner import scan
from modules.classifier import classify


ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description="Samsung One UI App Drawer 整理工具")
    commands = parser.add_subparsers(dest="command", required=True)
    scan_parser = commands.add_parser("scan", help="掃描可見的 App 與資料夾")
    scan_parser.add_argument("--serial", help="多台 USB 裝置時指定 ADB serial")
    classifier = commands.add_parser("classify", help="依 Google Play 台灣商店主要類別規劃")
    classifier.add_argument("--refresh", action="store_true", help="重新讀取 Google Play 商店頁面")
    commands.add_parser("preview", help="顯示最新分類預覽")
    args = parser.parse_args()
    try:
        if args.command == "scan":
            scan(ADB(args.serial), ROOT)
        elif args.command == "classify":
            classify(ROOT, args.refresh)
        elif args.command == "preview":
            print((ROOT / "data" / "classification_preview.md").read_text(encoding="utf-8"))
    except (RuntimeError, OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        print(f"操作停止：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
