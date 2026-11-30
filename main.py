import argparse
import json
from pathlib import Path
import subprocess
import sys

from modules.adb_manager import ADB
from modules.app_scanner import scan
from modules.bulk import apply_bulk, show_layout, verify_bulk, write_layout
from modules.classifier import classify, load_json
from modules.folder_manager import apply_pilot, pilot_plan, verify_pilot
from modules.manual_plan import draft_path, new_draft, plan_digest, preview_text, read_snapshot, save_snapshot
from modules.manual_sync import current_plan, sync_manual
from modules.phone_import import import_from_phone


ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description="Samsung One UI App Drawer 整理工具")
    commands = parser.add_subparsers(dest="command", required=True)
    scan_parser = commands.add_parser("scan", help="掃描可見的 App 與資料夾")
    scan_parser.add_argument("--serial", help="多台 USB 裝置時指定 ADB serial")
    phone_import = commands.add_parser("from-phone", help="讀取手機配置並更新手動草稿起點")
    phone_import.add_argument("--serial", help="多台 USB 裝置時指定 ADB serial")
    classifier = commands.add_parser("classify", help="依 Google Play 台灣商店主要類別規劃")
    classifier.add_argument("--refresh", action="store_true", help="重新讀取 Google Play 商店頁面")
    commands.add_parser("preview", help="顯示最新分類預覽")
    commands.add_parser("layout", help="讀取本機資料夾紀錄")
    apply = commands.add_parser("apply", help="整理單一分類或全量分類")
    mode = apply.add_mutually_exclusive_group(required=True)
    mode.add_argument("--category")
    mode.add_argument("--all", action="store_true")
    apply.add_argument("--serial")
    apply.add_argument("--dry-run", action="store_true")
    apply.add_argument("--yes", action="store_true", help="確認在手機上建立指定資料夾")
    verify = commands.add_parser("verify", help="對照 Checkpoint 重新掃描與驗證")
    verify.add_argument("--serial")
    verify.add_argument("--full", action="store_true", help="重新驗證整個抽屜")
    resume = commands.add_parser("resume", help="從全量整理 Checkpoint 繼續")
    resume.add_argument("--serial")
    sync = commands.add_parser("sync", help="預覽或同步手動分類草稿")
    sync_mode = sync.add_mutually_exclusive_group()
    sync_mode.add_argument("--dry-run", action="store_true")
    sync_mode.add_argument("--resume", action="store_true")
    sync.add_argument("--serial")
    sync.add_argument("--approved", help="啟動器的已確認預覽識別碼")
    args = parser.parse_args()
    try:
        if args.command == "scan":
            scan(ADB(args.serial), ROOT)
            inventory = load_json(ROOT / "data" / "apps_inventory.json")
            write_layout(ROOT, inventory["apps"], "完整抽屜掃描", inventory["evidence"])
        elif args.command == "from-phone":
            import_from_phone(ADB(args.serial), ROOT)
        elif args.command == "classify":
            classify(ROOT, args.refresh)
        elif args.command == "preview":
            print((ROOT / "data" / "classification_preview.md").read_text(encoding="utf-8"))
        elif args.command == "layout":
            show_layout(ROOT)
        elif args.command == "apply":
            if args.all:
                if args.dry_run:
                    print((ROOT / "data" / "classification_preview.md").read_text(encoding="utf-8"))
                elif args.yes or input("輸入 YES 確認全量整理：").strip() == "YES":
                    apply_bulk(ADB(args.serial), ROOT)
                return 0
            targets = pilot_plan(ROOT, args.category)
            print(f"分類 {args.category}：", flush=True)
            for target in targets:
                print(f"  {target['name']} · {target['package_name']}", flush=True)
            if not args.dry_run:
                if not args.yes and input("輸入 YES 確認實機操作：").strip() != "YES":
                    print("已取消")
                    return 0
                apply_pilot(ADB(args.serial), ROOT, args.category, targets)
        elif args.command == "verify":
            if (ROOT / "data" / "bulk_checkpoint.json").exists():
                if args.full:
                    verify_bulk(ADB(args.serial), ROOT)
                else:
                    show_layout(ROOT)
            else:
                verify_pilot(ADB(args.serial), ROOT)
        elif args.command == "resume":
            if not (ROOT / "data" / "bulk_checkpoint.json").exists():
                raise RuntimeError("找不到全量整理 Checkpoint")
            apply_bulk(ADB(args.serial), ROOT)
        elif args.command == "sync":
            if args.resume:
                sync_manual(ADB(args.serial), ROOT, resume=True)
                return 0
            plan = current_plan(ROOT)
            print(preview_text(plan), flush=True)
            if args.dry_run:
                return 0
            if args.approved:
                if args.approved != plan_digest(plan):
                    raise RuntimeError("草稿已變更，請重新確認同步預覽。")
            elif input("輸入 YES 確認同步到手機：").strip() != "YES":
                return 0
            if not plan["steps"]:
                if plan["singletons"] or plan["empty"]:
                    save_snapshot(draft_path(ROOT), new_draft(read_snapshot(ROOT / "data" / "folder_layout.json")))
                print("沒有需要套用的手機變更。")
                return 0
            sync_manual(ADB(args.serial), ROOT, approved_plan=plan)
    except (RuntimeError, OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        print(f"操作停止：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
