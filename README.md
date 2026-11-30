# OneSort

**v0.1.0** · 手動分類與手機同步

在 Windows 編輯 App 分類、儲存草稿，並透過 USB ADB 將確認的配置同步到 Samsung One UI Home 的應用程式畫面。CLI 也支援依 Google Play 台灣商店類別產生分類預覽。
<img width="1920" height="1032" alt="image" src="https://github.com/user-attachments/assets/4b85a45f-9e6a-485e-920c-360cf544b596" />


## Windows 啟動器

在專案根目錄雙擊 `OneSort.exe`。在「手動分類」可新增或改名資料夾，使用 Ctrl／Shift 多選 App，將 App 移到資料夾或抽屜。App 圖示取自手機畫面並按套件名稱快取，重掃手機可更新圖示。草稿會自動儲存在本機，可以離線編輯。

點擊「App 名稱」、「套件名稱」或「所在資料夾」欄名，可切換升冪與降冪。位置篩選可在「所有 App」使用；選取左側資料夾時，位置會跟著切換。名稱與套件篩選仍適用，清單標題會顯示符合條件的數量與總數。

按「同步到手機」會先開啟預覽，確認後才操作 One UI Home。最終只有一個 App 的資料夾會讓該 App 散置於抽屜。預覽會列出須解散並重建的資料夾。同步確認成員的歸屬，排序、資料夾色彩與抽屜頁面位置由 One UI 決定。

執行進度會顯示在「執行紀錄」。中斷後，手機配置如果還符合 Checkpoint，可使用「接續同步」。在手機手動調整資料夾或安裝 App 後，按「從手機更新」讀取現況。未衝突的草稿搬移會保留，兩邊都更改的 App 採用手機位置，原草稿與 Checkpoint 備份在 `data/recovery/`。更新後可以重新核對同步預覽。手機操作沿用專案的 `.venv` 和 Android SDK，請將啟動器留在專案根目錄。

若取得的是原始碼，可在設定好下節的 Python 環境後建立啟動器。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\build_launcher.ps1
```

## 環境

- Windows 11、Python 3.13、Android SDK Platform-Tools 與 Build-Tools（含 `aapt2`）
- 手機以 USB 連接並授權 USB 偵錯，使用 Samsung One UI Home
- 已核對 Samsung Galaxy Z Fold8 的摺疊外螢幕、Android 17 與 One UI Home 18.0.03.29

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py scan
.\.venv\Scripts\python.exe main.py classify
.\.venv\Scripts\python.exe main.py preview
```

`scan` 比對 App Drawer 圖示、資料夾成員、Android Launcher Activity 與已安裝 APK 的標籤資源。SDK 工具可放在 `ANDROID_HOME`、`ANDROID_SDK_ROOT`、Windows 預設 SDK 目錄或 PATH。掃描時請保持手機解鎖，維持相同摺疊狀態及方向。多台裝置時使用 `scan --serial SERIAL`。

`classify` 以套件名稱讀取台灣 Google Play 商店頁面，使用頁面結構化資料與[官方類別清單](https://support.google.com/googleplay/android-developer/answer/9859673?hl=zh-Hant)。只有公開套件名稱用於商店查詢，結果快取在本機。以 `classify --refresh` 重查所有已核實的套件。

`config.json` 的 `overrides` 可依套件名稱指定自訂資料夾名。`inferences` 可依套件名稱設定 `code` 與 `reason`，只在商店類別無法核實時採用。例如 `{"code": "TOOLS", "reason": "內建系統設定工具"}`。個別手機的推定可放在由 Git 排除的 `data/inferences.json`，檔案內直接以套件名稱對應該物件。新類別預設至少有兩個 App 才規劃建立資料夾，已有同名資料夾時優先使用。

## 產出

- `data/apps_inventory.json` 保存可見圖示、套件、Activity、原資料夾及身分比對狀態。
- `data/app_categories.json` 保存每個圖示的類別、來源、商店連結及建議動作。
- `data/classification_preview.md` 供確認分類與搬移方案。
- `data/folder_layout.json` 保存資料夾、App、套件名稱、散置 App 及紀錄時間。
- `data/manual_draft.json` 保存離線編輯的手動草稿，`data/manual_checkpoint.json` 保存同步進度。
- `screenshots/scan/` 保存每頁截圖與 UI 階層，資料夾內容保存為 UI 階層。

## 單一分類實機測試

先確認分類預覽，再執行以下命令。正式命令需要輸入 `YES`。

```powershell
.\.venv\Scripts\python.exe main.py apply --category "音樂與音訊" --dry-run
.\.venv\Scripts\python.exe main.py apply --category "音樂與音訊"
.\.venv\Scripts\python.exe main.py verify
```

實機流程支援同一抽屜頁、2 至 3 個散置 App 建立單一新資料夾。執行前重新掃描抽屜，只有目標圖示唯一且選取狀態核對一致才建立。若同名資料夾已含完全相同的 App，再次執行會報告已存在。

`data/checkpoint.json` 保存建立前的 App 和資料夾位置，以及建立、命名和驗證的階段。`verify` 重新掃描並比對整個抽屜，只接受計畫中的新資料夾和 App 移動。若命名後驗證中斷，可以重跑 `verify`。操作截圖與 UI 階層保存在 `screenshots/apply/` 和 `screenshots/verify/`。

## 全量整理與資料夾紀錄

```powershell
.\.venv\Scripts\python.exe main.py apply --all --dry-run
.\.venv\Scripts\python.exe main.py apply --all
.\.venv\Scripts\python.exe main.py layout
.\.venv\Scripts\python.exe main.py verify --full
.\.venv\Scripts\python.exe main.py resume
```

全量整理以最後產生的分類預覽為準，需要輸入 `YES`。每個分類整理完會核對資料夾成員，再更新本機紀錄。若舊資料夾的成員依方案都要移出，工具可將該資料夾改名為目的分類，再搬走其餘成員。

One UI 可能自動解散只剩一個 App 的舊資料夾。重掃確認剩餘 App 位於抽屜時，工具在 `launcher_adjustments` 記錄這項變更。

`layout` 讀取本機紀錄，無需連接手機。若曾在手機上手動整理、安裝或移除 App，執行 `scan` 更新紀錄。需要核對全量方案是否仍與實機一致時用 `verify --full`。

全量整理以 `data/bulk_checkpoint.json` 記錄已完成的分類與當前操作。中斷後可用 `resume` 繼續。若操作是否落地無法從實機資料夾辨識，工具會停在該分類。增量整理仍待實作。
