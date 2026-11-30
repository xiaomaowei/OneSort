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
from tkinter import messagebox, ttk


ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
DATA = ROOT / "data"
FONT = "Microsoft JhengHei UI"
INK = "#17233a"
MUTED = "#485972"
SURFACE = "#f0f4f9"
WHITE = "#ffffff"
ACCENT = "#1846ab"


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
        self.plan = {}
        self.folders = {}
        self.query = tk.StringVar()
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
        style.configure("Treeview", background=WHITE, fieldbackground=WHITE, rowheight=31)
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
        self.button(toolbar, "重掃手機", lambda: self.run("重掃手機", "scan"), "Primary.TButton")
        self.classify_button = self.button(toolbar, "產生分類預覽",
                                           lambda: self.run("產生分類預覽", "classify"))
        self.button(toolbar, "實機驗證", lambda: self.run("實機驗證", "verify", "--full"))
        self.action_menu = tk.Menu(self.window, tearoff=False, font=(FONT, 10))
        self.action_menu.add_command(label="整理單一分類…", command=self.choose_category)
        self.action_menu.add_command(label="執行全量整理…", command=self.apply_all)
        self.action_menu.add_command(label="從中斷位置繼續…", command=self.resume)
        organize = ttk.Menubutton(toolbar, text="整理手機", menu=self.action_menu, padding=(14, 8))
        organize.pack(side="left")
        self.controls.append(organize)
        ttk.Label(toolbar, textvariable=self.summary, foreground=MUTED).pack(side="right")

        self.tabs = ttk.Notebook(self.window)
        self.tabs.pack(fill="both", expand=True, padx=20)
        self.layout_tab = ttk.Frame(self.tabs, padding=12, style="Surface.TFrame")
        self.preview_tab = ttk.Frame(self.tabs, padding=12, style="Surface.TFrame")
        self.log_tab = ttk.Frame(self.tabs, padding=12, style="Surface.TFrame")
        self.tabs.add(self.layout_tab, text="資料夾清單")
        self.tabs.add(self.preview_tab, text="分類預覽")
        self.tabs.add(self.log_tab, text="執行紀錄")
        self.build_layout()
        self.build_preview()
        self.build_log()

        footer = ttk.Frame(self.window, padding=(20, 8))
        footer.pack(fill="x")
        ttk.Label(footer, textvariable=self.notice).pack(side="left")
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=135)
        self.progress.pack(side="right")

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
        self.layout_tab.rowconfigure(1, weight=1)
        ttk.Label(self.layout_tab, text="資料夾", style="Surface.TLabel",
                  font=(FONT, 11, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 9))
        left = ttk.Frame(self.layout_tab, style="Surface.TFrame")
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 14))
        self.folder_table = self.table(left, (
            ("folder", "名稱", 170, False), ("count", "App", 55, False)))
        self.folder_table.bind("<<TreeviewSelect>>", self.refresh_apps)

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
        right = ttk.Frame(self.layout_tab, style="Surface.TFrame")
        right.grid(row=1, column=1, sticky="nsew")
        self.app_table = self.table(right, (
            ("name", "App 名稱", 220, True), ("package", "套件名稱", 210, True),
            ("folder", "所在資料夾", 102, False)))

    def build_preview(self):
        top = ttk.Frame(self.preview_tab, style="Surface.TFrame")
        top.pack(fill="x", pady=(0, 10))
        ttk.Label(top, textvariable=self.preview_summary, style="Surface.TLabel").pack(side="left")
        ttk.Button(top, text="開啟完整預覽", command=self.open_preview).pack(side="right")
        panel = ttk.Frame(self.preview_tab, style="Surface.TFrame")
        panel.pack(fill="both", expand=True)
        self.preview_table = self.table(panel, (
            ("category", "Google Play 類別", 145, True), ("name", "App 名稱", 200, True),
            ("origin", "原位置", 105, False), ("action", "預計動作", 166, True),
            ("source", "來源", 100, False)))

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
            self.plan = read_json("app_categories.json")
            checkpoint = read_json("bulk_checkpoint.json")
        except (ValueError, OSError) as exc:
            self.notice.set(f"無法讀取本機紀錄 · {exc}")
            return
        data = self.layout_data
        folders = data.get("folders", {})
        loose = data.get("ungrouped_apps", [])
        total = data.get("app_count")
        self.summary.set(f"{total} 個 App　·　{len(folders)} 個資料夾" if total is not None else "尚未掃描手機")
        self.last_record.set(f"本機紀錄　{timestamp(data.get('recorded_at'))}"
                             if data else "本機紀錄尚未建立")
        self.folders = {name: [(app, name) for app in apps] for name, apps in folders.items()}
        self.folders[None] = [(app, "散置") for app in loose]
        all_apps = sorted((item for apps in self.folders.values() for item in apps),
                          key=lambda item: item[0]["name"].casefold())
        self.folder_groups = [("所有 App", all_apps), *[(name, self.folders[name]) for name in folders],
                              ("散置 App", self.folders[None])]
        current = self.folder_table.selection()
        self.fill(self.folder_table, [(name, len(apps)) for name, apps in self.folder_groups])
        selection = current[0] if current and int(current[0]) < len(self.folder_groups) else "0"
        self.folder_table.selection_set(selection)
        self.refresh_apps()

        source = {"play": "Google Play", "inferred": "推定", "pending": "待確認", "override": "自訂"}
        entries = self.plan.get("apps", [])
        self.preview_summary.set(f"{len(entries)} 個 App　·　{timestamp(self.plan.get('generated_at'))}"
                                 if entries else "先掃描手機，再產生分類預覽")
        self.fill(self.preview_table, [
            (row["category"] or "待確認", row["name"], row["folder"] or "散置",
             row["action"], source.get(row["category_source"], row["category_source"]))
            for row in sorted(entries, key=lambda row: (row["category"] or "", row["name"].casefold()))
        ])
        waiting = checkpoint.get("status") == "running"
        self.classify_button.state(["disabled"] if waiting else ["!disabled"])
        self.action_menu.entryconfigure(0, state="disabled" if waiting or not entries else "normal")
        self.action_menu.entryconfigure(1, state="disabled" if waiting or not entries else "normal")
        self.action_menu.entryconfigure(2, state="normal" if waiting else "disabled")
        self.notice.set(data.get("status", "就緒 · 掃描需要 USB ADB 連線"))

    def refresh_apps(self, *_):
        chosen = self.folder_table.selection()
        if not chosen or not getattr(self, "folder_groups", None):
            return
        name, apps = self.folder_groups[int(chosen[0])]
        term = self.query.get().strip().casefold()
        rows = [(app["name"], app["package_name"] or "待核實", folder) for app, folder in apps
                if not term or term in app["name"].casefold() or term in (app["package_name"] or "").casefold()]
        self.detail_title.set(f"{name}（{len(rows)}）")
        self.fill(self.app_table, rows)

    def open_preview(self):
        path = DATA / "classification_preview.md"
        try:
            os.startfile(path)
        except OSError:
            messagebox.showinfo("尚無預覽", "請先產生分類預覽。", parent=self.window)

    def apply_all(self):
        if messagebox.askyesno("確認全量整理", "請先核對分類預覽。全量整理會搬移 App，並可能重新命名或解散既有資料夾。現在開始嗎？",
                               default="no", parent=self.window):
            self.run("全量整理", "apply", "--all", "--yes")

    def resume(self):
        if messagebox.askyesno("繼續整理", "要依目前的 Checkpoint 接續未完成的手機整理嗎？",
                               default="no", parent=self.window):
            self.run("接續整理", "resume")

    def choose_category(self):
        groups = {}
        for row in self.plan.get("apps", []):
            if row["category"]:
                groups.setdefault(row["category"], []).append(row)
        choices = sorted(name for name, rows in groups.items()
                         if 2 <= len(rows) <= 3 and all(row["package_name"] and row["folder"] in (None, name)
                                                        for row in rows))
        if not choices:
            messagebox.showinfo("單一分類", "目前沒有適合單獨測試的分類。", parent=self.window)
            return
        dialog = tk.Toplevel(self.window)
        dialog.title("整理單一分類")
        dialog.resizable(False, False)
        dialog.transient(self.window)
        dialog.grab_set()
        content = ttk.Frame(dialog, padding=20)
        content.pack(fill="both", expand=True)
        ttk.Label(content, text="選擇要在手機上整理的分類").pack(anchor="w")
        select = ttk.Combobox(content, values=choices, state="readonly", width=30)
        select.pack(fill="x", pady=(8, 10))
        select.current(0)
        select.focus_set()

        def accept():
            category = select.get()
            apps = "\n".join(row["name"] for row in groups[category])
            if messagebox.askyesno("確認單一分類", f"要整理「{category}」的 App 嗎？\n\n{apps}",
                                   default="no", parent=dialog):
                dialog.destroy()
                self.run(f"整理 {category}", "apply", "--category", category, "--yes")

        ttk.Button(content, text="確認整理…", command=accept).pack(side="right")
        ttk.Button(content, text="取消", command=dialog.destroy).pack(side="right", padx=8)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())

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
