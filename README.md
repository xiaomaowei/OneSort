# OneSort

透過 USB ADB 掃描 Samsung One UI Home 的應用程式畫面，依 Google Play 台灣商店的主要類別產生繁體中文資料夾預覽。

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
- `screenshots/scan/` 保存每頁截圖與 UI 階層，資料夾內容保存為 UI 階層。

目前 CLI 支援掃描與預覽。資料夾搬移、確認後執行與中斷恢復仍待實機驗證。
