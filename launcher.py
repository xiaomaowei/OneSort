import ctypes
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from modules.app_icons import icon_path
from modules.manual_plan import (draft_path, edited, layout_rows, make_manual_plan, new_draft,
                                 plan_digest, preview_text, save_snapshot, validate_name)


ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
DATA = ROOT / "data"
FONT = "Microsoft JhengHei UI"
INK = "#17233a"
MUTED = "#485972"
SURFACE = "#f0f4f9"
WHITE = "#ffffff"
ACCENT = "#1846ab"
ALL_APPS = object()
ALL_LOCATIONS = "全部位置"
APP_COLUMNS = (
    ("name", "#0", "App 名稱"),
    ("package_name", "package", "套件名稱"),
    ("folder", "folder", "所在資料夾"),
)


def read_json(name):
    path = DATA / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def timestamp(value):
    return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M") if value else "尚無紀錄"


def worker_python():
    bundled_environment = ROOT / ".venv" / "Scripts" / "python.exe"
    if bundled_environment.is_file():
        return bundled_environment
    if not getattr(sys, "frozen", False):
        return Path(sys.executable)
    raise RuntimeError("找不到專案的 .venv。請先依 README 安裝 Python 依賴。")


class Launcher:
    def __init__(self, window):
        self.window = window
        self.events = Queue()
        self.running = False
        self.controls = []
        self.layout_data = {}
        self.draft = {}
        self.stale = False
        self.sync_pending = False
        self.editor_controls = []
        self.app_icons = {}
        self.visible_apps = []
        self.query = tk.StringVar()
        self.name_filter = tk.StringVar()
        self.package_filter = tk.StringVar()
        self.location_filter = tk.StringVar(value=ALL_LOCATIONS)
        self.location_choices = {ALL_LOCATIONS: ALL_APPS}
        self.app_scope = ALL_APPS
        self.sort_field = "name"
        self.sort_descending = False
        self.notice = tk.StringVar(value="就緒")
        self.summary = tk.StringVar()
        self.last_record = tk.StringVar()
        self.preview_summary = tk.StringVar()
        self.detail_title = tk.StringVar(value="App 清單")

        window.title("OneSort")
        window.geometry("1040x690")
        window.minsize(880, 570)
        window.configure(background=SURFACE)
        window.protocol("WM_DELETE_WINDOW", self.close)
        icon = Path(__file__).resolve().parent / "assets" / "OneSort.ico"
        if icon.exists():
            window.iconbitmap(default=str(icon))
        self.styles()
        self.build()
        self.refresh()

    def styles(self):
        style = ttk.Style(self.window)
        style.theme_use("clam")
        style.configure(".", font=(FONT, 10), foreground=INK, background=SURFACE)
        style.configure("TButton", padding=(14, 8))
        style.configure("Primary.TButton", background=ACCENT, foreground=WHITE,
                        bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT)
        style.map("Primary.TButton", background=[("disabled", "#8795ad"), ("active", "#103a92")],
                  foreground=[("disabled", WHITE), ("active", WHITE)])
        style.configure("TNotebook", borderwidth=0, tabmargins=(0, 1, 0, 0))
        style.configure("TNotebook.Tab", padding=(17, 9))
        style.configure("Treeview", background=WHITE, fieldbackground=WHITE, rowheight=34)
        style.configure("Treeview.Heading", font=(FONT, 10, "bold"), background="#e6edf7")
        style.map("Treeview", background=[("selected", ACCENT)], foreground=[("selected", WHITE)])
        style.configure("Surface.TFrame", background=WHITE)
        style.configure("Surface.TLabel", background=WHITE)

    def build(self):
        header = tk.Frame(self.window, background=INK, padx=24, pady=17)
        header.pack(fill="x")
        brand = tk.Frame(header, background=INK)
        brand.pack(side="left")
        tk.Label(brand, text="OneSort", font=("Segoe UI", 25, "bold"),
                 foreground=WHITE, background=INK).pack(anchor="w")
        tk.Label(brand, text="Samsung One UI 應用程式整理", font=(FONT, 10),
                 foreground="#d2def2", background=INK).pack(anchor="w", pady=(2, 0))
        tk.Label(header, textvariable=self.last_record, font=(FONT, 10),
                 foreground="#d2def2", background=INK).pack(side="right", anchor="s", pady=4)

        toolbar = ttk.Frame(self.window, padding=(20, 14, 20, 12))
        toolbar.pack(fill="x")
        self.preview_button = self.button(toolbar, "同步到手機…", self.review_sync, "Primary.TButton")
        self.scan_button = self.button(toolbar, "從手機更新", self.import_phone)
        self.resume_button = self.button(toolbar, "接續同步…", self.resume)
        self.reset_button = self.button(toolbar, "以手機紀錄重開草稿…", self.reset_draft)
        ttk.Label(toolbar, textvariable=self.summary, foreground=MUTED).pack(side="right")

        footer = ttk.Frame(self.window, padding=(20, 8))
        footer.pack(side="bottom", fill="x")
        ttk.Label(footer, textvariable=self.notice).pack(side="left")
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=135)
        self.progress.pack(side="right")

        self.tabs = ttk.Notebook(self.window)
        self.tabs.pack(fill="both", expand=True, padx=20)
        self.layout_tab = ttk.Frame(self.tabs, padding=12, style="Surface.TFrame")
        self.preview_tab = ttk.Frame(self.tabs, padding=12, style="Surface.TFrame")
        self.log_tab = ttk.Frame(self.tabs, padding=12, style="Surface.TFrame")
        self.tabs.add(self.layout_tab, text="手動分類")
        self.tabs.add(self.preview_tab, text="同步預覽")
        self.tabs.add(self.log_tab, text="執行紀錄")
        self.build_layout()
        self.build_preview()
        self.build_log()

    def button(self, container, text, action, style="TButton"):
        button = ttk.Button(container, text=text, command=action, style=style)
        button.pack(side="left", padx=(0, 8))
        self.controls.append(button)
        return button

    def table(self, panel, columns):
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(0, weight=1)
        tree = ttk.Treeview(panel, columns=[key for key, *_ in columns], show="headings",
                            selectmode="browse")
        vertical = ttk.Scrollbar(panel, orient="vertical", command=tree.yview)
        horizontal = ttk.Scrollbar(panel, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        for key, label, width, stretch in columns:
            tree.heading(key, text=label, anchor="w")
            tree.column(key, width=width, minwidth=width, stretch=stretch)
        tree.tag_configure("even", background="#f5f8fc")
        return tree

    def build_layout(self):
        self.layout_tab.columnconfigure(1, weight=1)
        self.layout_tab.rowconfigure(3, weight=1)
        ttk.Label(self.layout_tab, text="資料夾", style="Surface.TLabel",
                  font=(FONT, 11, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 9))
        folder_actions = ttk.Frame(self.layout_tab, style="Surface.TFrame")
        folder_actions.grid(row=1, column=0, sticky="w", pady=(0, 8))
        self.editor_controls.extend([
            self.button(folder_actions, "新增資料夾", self.create_folder),
            self.button(folder_actions, "改名", self.rename_selected),
        ])
        left = ttk.Frame(self.layout_tab, style="Surface.TFrame")
        left.grid(row=2, column=0, rowspan=2, sticky="nsew", padx=(0, 14))
        self.folder_table = self.table(left, (
            ("folder", "名稱", 170, False), ("count", "App", 55, False)))
        self.folder_table.bind("<<TreeviewSelect>>", self.on_folder_selected)

        filters = ttk.Frame(self.layout_tab, style="Surface.TFrame")
        filters.grid(row=0, column=1, sticky="ew", pady=(0, 9))
        ttk.Label(filters, textvariable=self.detail_title, style="Surface.TLabel",
                  font=(FONT, 11, "bold")).pack(side="left")
        search = ttk.Entry(filters, textvariable=self.query, width=24)
        search.pack(side="right")
        ttk.Label(filters, text="搜尋 App", style="Surface.TLabel").pack(side="right", padx=(10, 8))
        self.query.trace_add("write", self.refresh_apps)
        self.window.bind("<Control-f>", lambda _event: (self.tabs.select(self.layout_tab),
                                                       search.focus_set(), search.selection_range(0, "end")))
        app_actions = ttk.Frame(self.layout_tab, style="Surface.TFrame")
        app_actions.grid(row=1, column=1, sticky="w", pady=(0, 8))
        self.editor_controls.extend([
            self.button(app_actions, "移到資料夾…", self.choose_move),
            self.button(app_actions, "移到抽屜", lambda: self.move_selected(None)),
        ])
        ttk.Label(app_actions, text="Ctrl／Shift 多選", style="Surface.TLabel",
                  foreground=MUTED).pack(side="left", padx=4)
        self.build_app_filters()
        right = ttk.Frame(self.layout_tab, style="Surface.TFrame")
        right.grid(row=3, column=1, sticky="nsew")
        self.app_table = self.table(right, (
            ("package", "套件名稱", 210, True),
            ("folder", "所在資料夾", 102, False)))
        self.app_table.configure(show="tree headings", selectmode="extended")
        self.app_table.column("#0", width=220, minwidth=155, stretch=True)
        for field, column, _ in APP_COLUMNS:
            self.app_table.heading(column, anchor="w", command=lambda key=field: self.sort_apps(key))
        self.update_app_headings()

    def build_app_filters(self):
        bar = ttk.Frame(self.layout_tab, style="Surface.TFrame")
        bar.grid(row=2, column=1, sticky="ew", pady=(0, 8))
        for column, label, value in (
            (0, "名稱", self.name_filter), (2, "套件", self.package_filter),
        ):
            ttk.Label(bar, text=label, style="Surface.TLabel").grid(row=0, column=column, padx=(0, 5))
            ttk.Entry(bar, textvariable=value, width=12).grid(
                row=0, column=column + 1, sticky="ew", padx=(0, 10))
            bar.columnconfigure(column + 1, weight=1)
        ttk.Label(bar, text="位置", style="Surface.TLabel").grid(row=0, column=4, padx=(0, 5))
        self.location_combo = ttk.Combobox(bar, textvariable=self.location_filter,
                                           state="readonly", width=15)
        self.location_combo.grid(row=0, column=5, sticky="ew", padx=(0, 10))
        bar.columnconfigure(5, weight=1)
        ttk.Button(bar, text="清除篩選", command=self.clear_app_filters).grid(row=0, column=6)
        for value in (self.name_filter, self.package_filter, self.location_filter):
            value.trace_add("write", self.refresh_apps)

    def clear_app_filters(self):
        for field, default in ((self.query, ""), (self.name_filter, ""), (self.package_filter, ""),
                               (self.location_filter, self.scope_location(self.app_scope))):
            if field.get() != default:
                field.set(default)

    def scope_location(self, scope):
        if scope is ALL_APPS:
            return ALL_LOCATIONS
        return f"資料夾 · {scope}" if scope else "散置 App"

    def on_folder_selected(self, *_):
        scope = self.selected_folder()
        self.location_combo.configure(state="readonly" if scope is ALL_APPS else "disabled")
        if scope != self.app_scope:
            self.app_scope = scope
            location = self.scope_location(scope)
            if self.location_filter.get() != location:
                self.location_filter.set(location)
                return
        self.refresh_apps()

    def update_app_headings(self):
        for field, column, label in APP_COLUMNS:
            direction = " ▼" if self.sort_descending else " ▲"
            suffix = direction if field == self.sort_field else ""
            self.app_table.heading(column, text=label + suffix)

    def sort_apps(self, field):
        self.sort_descending = not self.sort_descending if field == self.sort_field else False
        self.sort_field = field
        self.update_app_headings()
        self.refresh_apps()

    def build_preview(self):
        top = ttk.Frame(self.preview_tab, style="Surface.TFrame")
        top.pack(fill="x", pady=(0, 10))
        ttk.Label(top, textvariable=self.preview_summary, style="Surface.TLabel").pack(side="left")
        self.commit_button = ttk.Button(top, text="確認同步…", command=self.confirm_sync,
                                        style="Primary.TButton")
        self.commit_button.pack(side="right")
        self.controls.append(self.commit_button)
        self.preview = tk.Text(self.preview_tab, wrap="word", font=(FONT, 10), background="#f7f9fc",
                               foreground=INK, relief="flat", padx=12, pady=10, state="disabled")
        bar = ttk.Scrollbar(self.preview_tab, orient="vertical", command=self.preview.yview)
        self.preview.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.preview.pack(side="left", fill="both", expand=True)

    def build_log(self):
        text = tk.Text(self.log_tab, wrap="word", font=(FONT, 10), background="#f7f9fc",
                       foreground=INK, relief="flat", padx=12, pady=10, state="disabled")
        scrollbar = ttk.Scrollbar(self.log_tab, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        self.log = text

    def fill(self, table, rows):
        table.delete(*table.get_children())
        for index, values in enumerate(rows):
            table.insert("", "end", iid=str(index), values=values,
                         tags=("even",) if index % 2 else ())

    def refresh(self):
        try:
            self.layout_data = read_json("folder_layout.json")
            saved = read_json("manual_draft.json")
            checkpoint = read_json("manual_checkpoint.json")
            self.sync_pending = checkpoint.get("status") == "running"
            self.draft = saved if saved and edited(saved) else (
                new_draft(self.layout_data) if self.layout_data.get("app_count") else {})
            self.stale = bool(self.draft and self.draft["base"] != layout_rows(self.layout_data))
        except (ValueError, OSError) as exc:
            self.notice.set(f"無法讀取本機紀錄 · {exc}")
            return
        if self.layout_data:
            self.last_record.set(f"手機紀錄　{timestamp(self.layout_data.get('recorded_at'))}")
        else:
            self.last_record.set("尚無手機紀錄")
        self.app_icons.clear()
        self.render_draft()

    def selected_folder(self):
        chosen = self.folder_table.selection()
        if not chosen or not getattr(self, "folder_groups", None):
            return ALL_APPS
        return self.folder_groups[int(chosen[0])][0]

    def render_draft(self, selected=ALL_APPS):
        rows = self.draft.get("base", [])
        groups = {name: [] for name in sorted(self.draft.get("folders", []))}
        groups[None] = []
        all_apps = []
        for app in sorted(rows, key=lambda row: row["name"].casefold()):
            folder = self.draft["assignments"].get(app["package_name"], app["folder"])
            draft_row = app | {"folder": folder}
            groups[folder].append(draft_row)
            all_apps.append(draft_row)
        self.folder_groups = [(ALL_APPS, "所有 App", all_apps)]
        self.folder_groups.extend((folder, folder, apps) for folder, apps in groups.items() if folder)
        self.folder_groups.append((None, "散置 App", groups[None]))
        self.fill(self.folder_table, [(label, len(apps)) for _, label, apps in self.folder_groups])
        current = next((index for index, (key, _, _) in enumerate(self.folder_groups) if key == selected), 0)
        self.folder_table.selection_set(str(current))
        self.location_choices = {ALL_LOCATIONS: ALL_APPS, "散置 App": None}
        self.location_choices.update({f"資料夾 · {folder}": folder for folder in groups if folder})
        self.location_combo.configure(values=tuple(self.location_choices))
        if self.location_filter.get() not in self.location_choices:
            self.location_filter.set(ALL_LOCATIONS)
        self.on_folder_selected()
        self.summary.set(f"{len(rows)} 個 App　·　{len(groups) - 1} 個草稿資料夾")
        self.render_preview()
        self.scan_button.state(["!disabled"])
        self.resume_button.state(["!disabled"] if self.sync_pending else ["disabled"])
        self.preview_button.state(["!disabled"] if rows and not self.sync_pending else ["disabled"])
        self.reset_button.state(["!disabled"] if self.draft and not self.sync_pending and edited(self.draft)
                                else ["disabled"])
        for control in self.editor_controls:
            control.state(["!disabled"] if self.draft and not self.sync_pending else ["disabled"])
        status = ("同步尚未完成；若已在手機手動更改，請從手機更新" if self.sync_pending else
                  "手機紀錄已更新，請先核對草稿起點" if self.stale else
                  "草稿已儲存於電腦" if self.draft and edited(self.draft) else
                  "草稿與手機紀錄一致" if rows else "請先連接手機並從手機更新")
        self.notice.set(status)

    def render_preview(self):
        self.displayed_plan = None
        if self.sync_pending:
            content = "有一項手動同步尚待完成。若已在手機手動更改配置，請使用「從手機更新」。"
        elif self.stale:
            content = "手機紀錄已在草稿建立後更新。請以新紀錄重新開啟草稿。"
        elif not self.draft:
            content = "連接手機並從手機更新後，就能開始手動分類。"
        else:
            try:
                self.displayed_plan = make_manual_plan(self.draft)
                content = preview_text(self.displayed_plan)
            except RuntimeError as exc:
                content = str(exc)
        self.preview_summary.set("核對搬移明細，再確認同步")
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", content)
        self.preview.configure(state="disabled")
        self.commit_button.state(["!disabled"] if self.displayed_plan and edited(self.draft)
                                 else ["disabled"])

    def refresh_apps(self, *_):
        chosen = self.folder_table.selection()
        if not chosen or not getattr(self, "folder_groups", None):
            return
        scope, name, apps = self.folder_groups[int(chosen[0])]
        term = self.query.get().strip().casefold()
        name_filter = self.name_filter.get().strip().casefold()
        package_filter = self.package_filter.get().strip().casefold()
        location = self.location_choices.get(self.location_filter.get(), ALL_APPS) if scope is ALL_APPS else ALL_APPS
        selected_packages = {self.visible_apps[int(index)]["package_name"]
                             for index in self.app_table.selection()}
        selected_packages.discard(None)

        def matches(app):
            label = app["name"].casefold()
            package = (app["package_name"] or "").casefold()
            return ((term in label or term in package) and name_filter in label and package_filter in package
                    and (location is ALL_APPS or app["folder"] == location))

        self.visible_apps = sorted((app for app in apps if matches(app)),
                                   key=lambda app: (app[self.sort_field] or "").casefold(),
                                   reverse=self.sort_descending)
        visible = len(self.visible_apps)
        count = str(visible) if visible == len(apps) else f"{visible}／{len(apps)}"
        self.detail_title.set(f"{name}（{count}）")
        self.app_table.delete(*self.app_table.get_children())
        selected_rows = []
        for index, app in enumerate(self.visible_apps):
            package = app["package_name"]
            icon = self.load_app_icon(package)
            row = {"image": icon} if icon else {}
            self.app_table.insert("", "end", iid=str(index), text=app["name"],
                                  values=(package or "待核實", app["folder"] or "抽屜"),
                                  tags=("even",) if index % 2 else (), **row)
            if package in selected_packages:
                selected_rows.append(str(index))
        if selected_rows:
            self.app_table.selection_set(selected_rows)

    def load_app_icon(self, package):
        if package not in self.app_icons:
            path = icon_path(ROOT, package)
            icon = None
            if path and path.is_file():
                try:
                    icon = tk.PhotoImage(master=self.window, file=str(path))
                except tk.TclError:
                    pass
            self.app_icons[package] = icon
        return self.app_icons[package]

    def save_draft(self, folder):
        try:
            save_snapshot(draft_path(ROOT), self.draft)
        except OSError as exc:
            messagebox.showerror("草稿儲存失敗", str(exc), parent=self.window)
            self.refresh()
            return
        self.render_draft(folder)

    def ask_folder_name(self, title, previous=None):
        name = simpledialog.askstring(title, "資料夾名稱", initialvalue=previous or "", parent=self.window)
        if name is None:
            return None
        try:
            return validate_name(name, self.draft["folders"], previous)
        except RuntimeError as exc:
            messagebox.showinfo(title, str(exc), parent=self.window)
            return None

    def create_folder(self):
        name = self.ask_folder_name("新增資料夾")
        if name:
            self.draft["folders"].append(name)
            self.save_draft(name)

    def rename_selected(self):
        source = self.selected_folder()
        if not isinstance(source, str):
            messagebox.showinfo("改名", "先選取要改名的資料夾。", parent=self.window)
            return
        name = self.ask_folder_name("資料夾改名", source)
        if name and name != source:
            self.draft["folders"].remove(source)
            self.draft["folders"].append(name)
            for package, folder in self.draft["assignments"].items():
                if folder == source:
                    self.draft["assignments"][package] = name
            self.save_draft(name)

    def selected_apps(self):
        selected = [self.visible_apps[int(index)] for index in self.app_table.selection()]
        if not selected:
            messagebox.showinfo("批次移動", "先選取至少一個 App。", parent=self.window)
        elif any(not row["package_name"] for row in selected):
            messagebox.showinfo("批次移動", "選取項目包含套件未核實的 App，請先從手機更新。", parent=self.window)
            return []
        return selected

    def move_selected(self, folder, selection=None):
        selected = self.selected_apps() if selection is None else selection
        if selected:
            for row in selected:
                self.draft["assignments"][row["package_name"]] = folder
            self.save_draft(self.selected_folder())

    def choose_move(self):
        selected = self.selected_apps()
        if not selected:
            return
        if not self.draft["folders"]:
            messagebox.showinfo("批次移動", "請先新增目的資料夾。", parent=self.window)
            return
        dialog = tk.Toplevel(self.window)
        dialog.title("移到資料夾")
        dialog.resizable(False, False)
        dialog.transient(self.window)
        dialog.grab_set()
        content = ttk.Frame(dialog, padding=20)
        content.pack(fill="both", expand=True)
        ttk.Label(content, text=f"將 {len(selected)} 個 App 移到").pack(anchor="w")
        choice = ttk.Combobox(content, values=sorted(self.draft["folders"]), state="readonly", width=28)
        choice.pack(fill="x", pady=(8, 12))
        choice.current(0)
        choice.focus_set()

        def accept():
            folder = choice.get()
            dialog.destroy()
            self.move_selected(folder, selected)

        ttk.Button(content, text="移動到草稿", command=accept).pack(side="right")
        ttk.Button(content, text="取消", command=dialog.destroy).pack(side="right", padx=8)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())

    def reset_draft(self):
        if self.layout_data and messagebox.askyesno("重開草稿", "要放棄未同步修改，從最新的手機紀錄重新開始嗎？",
                                                   default="no", parent=self.window):
            self.draft = new_draft(self.layout_data)
            self.stale = False
            self.save_draft(ALL_APPS)

    def review_sync(self):
        self.render_preview()
        self.tabs.select(self.preview_tab)

    def import_phone(self):
        if self.sync_pending or (self.draft and edited(self.draft)):
            if not messagebox.askyesno(
                "從手機更新",
                "將讀取手機目前的位置並備份原草稿。沒有衝突的草稿搬移會保留，兩邊都改動的 App 會採用手機位置。要繼續嗎？",
                default="no", parent=self.window
            ):
                return
        self.run("從手機更新", "from-phone")

    def confirm_sync(self):
        plan = self.displayed_plan
        if plan and edited(self.draft) and messagebox.askyesno(
            "確認同步", f"要套用目前預覽嗎？共 {len(plan['moves'])} 個手機 App 位置會變更。",
            default="no", parent=self.window
        ):
            self.run("同步到手機", "sync", "--approved", plan_digest(plan))

    def resume(self):
        if messagebox.askyesno("繼續整理", "要依目前的 Checkpoint 接續未完成的手機整理嗎？",
                               default="no", parent=self.window):
            self.run("接續同步", "sync", "--resume")

    def run(self, title, *args):
        if self.running:
            return
        self.running = True
        for button in self.controls:
            button.state(["disabled"])
        self.tabs.select(self.log_tab)
        self.append_log(f"\n{title}　{datetime.now():%H:%M:%S}\n")
        self.notice.set(f"{title}進行中")
        self.progress.start(14)
        Thread(target=self.run_worker, args=(title, args), daemon=True).start()
        self.window.after(60, self.drain_events)

    def run_worker(self, title, args):
        try:
            command = [str(worker_python()), "-u", str(ROOT / "main.py"), *args]
            environment = os.environ | {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
            logs = ROOT / "logs"
            logs.mkdir(exist_ok=True)
            log = logs / f"launcher-{datetime.now():%Y%m%d-%H%M%S-%f}.log"
            with log.open("w", encoding="utf-8") as file, subprocess.Popen(
                command, cwd=ROOT, env=environment, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
                errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
            ) as process:
                for line in process.stdout:
                    file.write(line)
                    file.flush()
                    self.events.put(("log", line))
                code = process.wait()
            self.events.put(("complete", (title, code, log)))
        except (OSError, RuntimeError) as exc:
            self.events.put(("log", f"{exc}\n"))
            self.events.put(("complete", (title, 1, None)))

    def append_log(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")

    def drain_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "log":
                    self.append_log(value)
                else:
                    title, code, path = value
                    self.running = False
                    self.progress.stop()
                    for control in self.controls:
                        control.state(["!disabled"])
                    self.refresh()
                    self.notice.set(f"{title}{'完成' if code == 0 else '未完成 · 請查看執行紀錄'}")
                    if path:
                        self.append_log(f"執行紀錄 · {path}\n")
        except Empty:
            if self.running:
                self.window.after(60, self.drain_events)

    def close(self):
        if self.running:
            messagebox.showinfo("工作進行中", "請等目前操作收尾再關閉 OneSort。", parent=self.window)
        else:
            self.window.destroy()


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    workspace = hashlib.sha256(str(ROOT).casefold().encode("utf-8")).hexdigest()[:20]
    mutex = kernel.CreateMutexW(None, False, f"Local\\OneSort-{workspace}")
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if ctypes.get_last_error() == 183:
            return
        window = tk.Tk()
        Launcher(window)
        if getattr(sys, "frozen", False):
            # Worker Python should discover DLLs from its own installation.
            kernel.SetDllDirectoryW(None)
        window.mainloop()
    finally:
        kernel.CloseHandle(mutex)


if __name__ == "__main__":
    main()
