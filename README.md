# Mac Remote Viewer

原生 macOS App：雙擊 PVE 下載的 `.vv` 開啟 SPICE 遠端畫面，並提供雙向純文字剪貼簿。

第一版範圍見 `macOS-PVE-Remote-Viewer-技術規劃.md`。目前完成階段 A／B 的專案骨架、Parser、session 狀態與 CocoaSpice 連線適配；剪貼簿走 SPICE vdagent。實機 PVE 連線仍待用新下載的 `.vv` 驗證。

## 下載與目前狀態

- [v0.1.0-alpha.2](https://github.com/jason22432150/macOS-Remote-Viewer/releases/tag/v0.1.0-alpha.2) 是目前的 Apple Silicon ARM64 預發布安裝版，未經 Apple 公證。DMG 的最低 macOS 版本取決於該次建置及內嵌程式庫；Swift Core 的 macOS 14 基準不代表這份 DMG 支援 macOS 14。
- [畫面尺寸問題 #1](https://github.com/jason22432150/macOS-Remote-Viewer/issues/1) 的修正已經由 [PR #2](https://github.com/jason22432150/macOS-Remote-Viewer/pull/2) 合併至 `main`，**不包含在 Alpha 2**。真實 PVE 中「Guest 重開後卡在 64×64」和「先前 58 像素的高度差」仍需分開驗證。測試方式見 [PVE / macOS 實機回歸驗證](docs/runtime-validation.md)。

## 本機 MCP 診斷（開發版，預設關閉）

1. 使用包含此功能的 App 建置（**Alpha 2 正式下載沒有此功能**）。打開 **Mac Remote Viewer → 設定 → 診斷 → 本機 MCP 診斷**。保持 App 執行，可先接上一個工作階段。
2. 在同一台 Mac、同一個 macOS 使用者下，手動設定 AI 客戶端。下例假設 App 放在 `/Applications`；若安裝位置不同，請改用實際的絕對路徑。不要用 `open -a` 或設定 URL。
3. 先讓 AI 呼叫 `get_app_info`，再呼叫 `list_sessions` 取得工作階段 ID。例如：「只使用 Mac Remote Viewer 的 MCP 工具，列出工作階段，說明為什麼所選工作階段可能沒有套用解析度。」

**Codex**：依 [Codex MCP 文件](https://developers.openai.com/codex/mcp)，在本機 `~/.codex/config.toml` 加入：

```toml
[mcp_servers.mac_remote_viewer]
command = "/Applications/Mac Remote Viewer.app/Contents/MacOS/Mac Remote Viewer"
args = ["--mcp"]
```

**Claude Code**：依 [Claude Code MCP 文件](https://code.claude.com/docs/en/mcp)，例如只在目前專案的本機設定加入：

```bash
claude mcp add --transport stdio --scope local mac-remote-viewer -- \
  "/Applications/Mac Remote Viewer.app/Contents/MacOS/Mac Remote Viewer" --mcp
```

**Claude Desktop**：依 [本機 MCP 設定指南](https://modelcontextprotocol.io/docs/2026-07-28/develop/connect-local-servers)，開啟 Settings → Developer → Edit Config（`~/Library/Application Support/Claude/claude_desktop_config.json`）。把以下設定合併進原本的 JSON，再重新啟動客戶端：

```json
{
  "mcpServers": {
    "mac-remote-viewer": {
      "command": "/Applications/Mac Remote Viewer.app/Contents/MacOS/Mac Remote Viewer",
      "args": ["--mcp"]
    }
  }
}
```

| 工具 | 回傳內容 |
| --- | --- |
| `get_app_info` | MCP 版本、診斷資料是否可用 |
| `list_sessions` | 不透明的工作階段 ID 與狀態 |
| `get_connection_status` | 連線狀態、錯誤分類、是否已顯示首幀 |
| `get_resolution_status` | 最近送出的尺寸、遠端回報尺寸、Agent 能力、重試狀態 |
| `get_recent_events` | 近期抽樣的狀態轉換，可依工作階段篩選 |
| `diagnose_session` | 依目前證據整理可能原因和下一步，不能保證是根因 |

工作階段工具使用 `session_id`；事件工具另有選填 `limit`（1–64，預設 20）。資料約每 0.4 秒更新，只保留最多 32 個工作階段和 64 筆近 5 分鐘事件，不會存到磁碟。工作階段關閉後不再匯出，停用或 App 結束就不能讀取。若統計資料超過 3 秒未更新，也不會使用。

只有本機 stdio 和同一 macOS 使用者的 Unix socket，無 HTTP、TCP、遠端控制、截圖、主機/IP、票證、剪貼簿、原始 `.vv` 或日誌。**AI 客戶端仍可能將工具結果傳給它使用的模型服務**，因此請只連接你信任的本機客戶端。預設不改其他 App 偏好、AI 設定或 VM，也不會自動安裝或新增用戶端設定。

支援 [MCP 2026-07-28 與舊版握手](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning)，含 2025-11-25、2025-06-18、2025-03-26 的 stdio。診斷資料 unavailable 時，先確認 App 正在執行、開關已開、客戶端不是在另一台電腦或遠端開發環境執行。

## 開發環境需求

- Apple Silicon Mac，需能執行下列 Xcode。Swift Core 的平台基準是 macOS 14（`@Observable`），不是完整 App 或安裝包的相容性承諾。
- Xcode 27（完整 IDE，不是只有 Command Line Tools）
- Homebrew 的 `spice-gtk`、`glib`、`gstreamer`（本機已可作為原型連結來源）
- 一份**新下載**的 PVE `.vv`（票證會過期；請勿把真實連線檔提交到 git）

## 建置

1. 確認命令列使用完整 Xcode：

```bash
sudo xcode-select -s /Applications/Xcode.app/Contents/Developer
xcodebuild -version
```

目的：讓 `xcodebuild` 使用 Xcode.app，而不是 Command Line Tools。  
影響：需要管理員密碼，會改變全系統開發者目錄。  
預期：輸出 `Xcode 27.x`。

2. 產生原型連結設定（Homebrew 路徑，僅供開發）：

```bash
./BuildSupport/generate-xcconfig.sh
```

目的：把 `pkg-config` 的 header／library 路徑寫入 `BuildSupport/Generated.xcconfig`。  
影響：只寫入該檔，不安裝套件。  
預期：終端顯示「已寫入 …Generated.xcconfig」。

3. 執行 Core 測試：

```bash
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
swift test
```

4. 取得鎖定的 CocoaSpice 並套用 Homebrew overlay：

```bash
./BuildSupport/bootstrap-cocoaspice.sh
```

目的：clone 鎖定 commit 到 `ThirdParty/CocoaSpice`（不進 git），把靜態 GStreamer／`spice_util_set_main_context` 換成 Homebrew 可連結的版本。  
影響：只寫入該目錄。  
預期：終端顯示「CocoaSpice 已就緒」。

5. 用 Xcode 開啟 `MacRemoteViewer.xcodeproj`，Run。

## 個人自用：優先使用精簡版

本專案以 Apple Silicon Mac 和 PVE Guest 的個人使用為主要目標。已發布的 Alpha 2 與 [第三方來源及建置證據候選](https://github.com/jason22432150/macOS-Remote-Viewer/releases/tag/v0.1.0-alpha.2-source-evidence) 分開提供；這不代表完整對應原始碼、散布審查或實機驗收已完成。個人建置產物不用於公開發布，Intel 不在目前 Alpha 支援範圍。

使用完整 Xcode、Python 3.11+、已安裝的 Homebrew 建置工具（pkgconf、spice-gtk、glib、gstreamer、meson、ninja、gettext、gobject-introspection、vala）及 lockfile 內的版本。建置前先核對版本；若 Homebrew 已更新，腳本會停止而不是自動降級或改寫套件。

```bash
bash BuildSupport/build-personal.sh
```

目的：從目前已提交的 Git HEAD 建立獨立工作目錄，建置強化版 spice-gtk 及精簡版 arm64 DMG。
影響：下載鎖定來源與 Python 建置依賴，只寫入 build/personal-*，不執行 sudo、不修改 Homebrew、不安裝 App、不上傳。
預期：成功後顯示 MRV_PERSONAL_BUILD_OK 及 build/personal-*/install/ 內的 DMG、SHA-256 和 SBOM。失敗時保留工作目錄供診斷；勿把真實 .vv 或密碼提交到 Git。

例行 CI 保留核心、TLS、接收限制、精簡版完整 SPICE Runtime、影像解碼與打包測試；需要完整第三方來源及重複壓力實驗時，手動執行 CI 並啟用 full_audit。舊版完整稽核工具仍保留。需要從頭驗證本機建置腳本時，手動執行同一 CI 並啟用 personal_build；該工作不會上傳個人安裝 DMG。一般 push 不重複執行這個工作，除非 commit 訊息明確含 `[personal-build]`。

## 歷史預覽打包流程（非目前個人使用目標）

沒有 Developer ID 也可以產出 DMG。對方從 GitHub 下載會被標隔離屬性，第一次要「仍要打開」。

```bash
./BuildSupport/package-portable.sh
```

目的：建置 Release，把 spice-gtk／GLib／GStreamer 等 dylib 打進 App，ad-hoc 簽署後做成 DMG。  
影響：寫入 `dist/` 與 `build/package/`，不修改 Homebrew 套件。  
預期：出現 `dist/MacRemoteViewer-*-arm64.dmg`、`.sha256`；映像內有 App、「應用程式」捷徑與 `如何開啟.txt`。

正式公開 Release 須待散布證據與驗收完成；不要把 `dist/` 或個人建置安裝檔提交進 git。首版歷史準備流程見 [Alpha 發布清單](docs/alpha-release-preparation.md)。

對方打開 DMG 後：

1. 把 `Mac Remote Viewer` 拖到同一個視窗裡的 Applications
2. 退出磁碟映像
3. macOS 27 沒有 Launchpad。從 Finder「應用程式」打開一次，或 Spotlight 搜尋英文名稱 **Mac Remote Viewer**（排在 Lunport 與 Maccy 之間）。若 Apps 網格還沒出現，關掉 Spotlight 再開一次；必要時登出再登入
4. 第一次：Control-點 App → 打開；或「系統設定 → 隱私權與安全性 → 仍要打開」
5. 進階：`xattr -cr "/Applications/Mac Remote Viewer.app"`

目前 bottle 是本機 Homebrew 建置，**只保證 Apple Silicon、與打包機相同的 macOS 大版本**。換成別的 macOS／Intel 會打不開。

## 使用

- 第一次請先從「應用程式」打開 App 一次，讓 Launch Services 註冊 `.vv`
- 之後即可雙擊 PVE 下載的 `.vv`，App 會立即嘗試切到前景、恢復最小化的主視窗並建立新分頁，不必等遠端連線完成。若仍開錯 App，在 Finder 資訊視窗「打開方式」指定 **Mac Remote Viewer** 並「全部更改」。macOS Spaces／全螢幕及前景切換仍受系統管理，實機待確認。
- 也可拖放到視窗或 Dock 圖示，或用選單「開啟 .vv…」
- 快捷鍵依連線檔：全螢幕、釋放游標、`Ctrl+Alt+Ins` 傳送 `Ctrl+Alt+Del`（不是原組合）。
- 遠端畫面上方持續顯示目前連線的滑鼠／鍵盤釋放快捷鍵（預設 `Control + Option + R`），適用絕對與相對滑鼠。若快捷鍵無效，按 `Command + Tab` 切換 App，或選擇「工作階段 → 釋放滑鼠／鍵盤」。重新點擊遠端畫面即可恢復控制。相對滑鼠可切換回絕對滑鼠以解除相對擷取。
- 剪貼簿由 CocoaSpice／spice-vdagent 自動雙向同步；Guest 需安裝 spice-vdagent。
- Mac Command 對應遠端 Super／Windows 鍵，而非 Ctrl。Linux 終端機通常使用 `Control + Shift + V` 貼上、`Control + Shift + C` 複製；一般 GUI 可使用 `Control + V`／`Control + C`。Command 組合鍵的非修飾鍵採單次按下／放開，避免 macOS 選單攔截 KeyUp 後遠端卡鍵；普通按鍵及 Ctrl 組合仍保留按住行為。
- 依視窗調整 guest 解析度也走 vdagent。Windows 通常會立刻改；Linux（尤其 Kali 預設 XFCE）常只更新 xrandr 可用模式、桌面不套用。可在 guest 執行 `xrandr --output Virtual-1 --auto`，或在設定改選固定解析度

## 已知限制

- 可攜包內嵌 Homebrew dylib，不是 UTM 的靜態 GStreamer／spice-gtk fork。GLib worker 跑在 default main context。
- 沒有 Developer ID：可以打包，但不能公證。下載後會有隔離屬性警告。
- Homebrew bottle 若以 macOS 27 建置，打出來的 DMG 目前只保證在 Apple Silicon 的 macOS 27 執行。
- 尚未完成音效、多顯示器、圖片剪貼簿、USB、PVE API 自動換票。
- Kali／XFCE 等 Linux 桌面可能不套用 SPICE monitors config；App 會重試並在 status bar 提示，無法在 client 端強制改 guest 桌面解析度。

### 診斷日誌容量

日誌預設每檔最多 5 MiB，同一天保留目前檔及三個輪替檔（合計上限約 20 MiB／日）；超過 30 天的本程式日誌與輪替檔會清理。日誌寫入不跟隨 symlink。

### 崩潰報告與安全問題回報

App 啟動時會將自身的 POSIX Core Dump 軟、硬上限限制為 0，但 macOS 仍可能建立診斷報告（例如 `.ips`）。本專案目前沒有自行上傳 Crash Report 的功能；系統診斷與分享設定由 macOS 管理。不要將報告視為已自動去識別化。

回報問題時，優先提供 App 版本、macOS 版本、晶片架構、重現步驟、固定錯誤分類、相關時間及經檢查的診斷日誌。請使用測試 VM 與重新下載的測試 `.vv` 重現，不要公開上傳真實 `.vv`、Core Dump、完整記憶體、完整 Crash Report、原始剪貼簿、PVE Ticket、Proxy 帳密、簽名目的地或包含私人資訊的畫面。即使是系統產生的報告，也可能包含路徑、使用者名稱、例外文字及其他敏感資料；必要時只手動摘錄已確認可分享的例外類型與堆疊框架，先檢查再分享。若已暴露憑證，應依 PVE／代理伺服器管理流程撤銷或更換，不能只依賴刪除貼文。

本程式不修改系統的崩潰回報政策、不清除系統診斷檔，也不能保證 Swift、Objective-C、原生函式庫、作業系統或 GPU 中所有敏感資料副本都被覆寫。現有日誌及系統報告可能早於安全修正。

### 連線檔安全清理

連線檔須為一般檔案，不接受 symlink 或 FIFO。成功連線且允許刪除時，程式會先在同目錄建立私有 `.macremoteviewer-cleanup-*` 暫存目錄，原子移動檔案並核對 inode / device / size / mtime 後才刪除。若原路徑被其他檔案占用而無法安全還原，暫存目錄會保留原檔，請手動檢查（Finder 可用 Command+Shift+. 顯示隱藏檔）。此機制不保證抵抗具有相同使用者權限的惡意程式。

### 建置相依版本驗證

`python3 BuildSupport/check-dependencies.py --strict`：核對實際 Homebrew 連結版本是否符合 lockfile，發現版本漂移即失敗，不自動降級或修改系統。開發者可不加 `--strict` 取得差異報告；更新鎖定版本前須重新驗證 CI。CocoaSpice bootstrap 直接使用 lockfile 的 Git revision。此檢查鎖定三個直接原生依賴，並記錄全部已安裝 formula，尚非完整可重現的傳遞依賴安裝器。

### 本機游標顯示

設定 → 滑鼠 → **顯示本機游標**（預設開啟）。全域設定會保存並立即套用至已開啟的工作階段；舊版設定缺少此欄位時亦預設開啟。關閉時只在有效擷取的遠端畫面內隱藏 macOS 游標，不改變 guest 游標繪製及輸入。黑邊、釋放擷取、斷線、分頁切換、失焦時恢復本機游標。相對滑鼠擷取時 macOS 游標位置固定，若同時看到本機和遠端游標，可關閉此設定。

### 相對滑鼠擷取

連線後按工具列「相對滑鼠」，等待 SPICE server 接受模式，再點擊遠端畫面以擷取游標。釋放快捷鍵依 .vv 設定（預設 Ctrl+Alt+R）；切換分頁、視窗失焦、切換回絕對模式或斷線也會釋放。伺服器可能拒絕模式變更，此時不鎖定游標。此功能需實機測試。標準 SPICE Inputs Channel / CocoaSpice 未提供原生水平滾輪。設定 → 滑鼠 → 水平滾輪相容模式（預設關閉）可將主要水平方向手勢轉為 Shift＋垂直滾輪；只有支援此快捷操作的 guest 應用程式才會水平捲動。

### CI 預覽 DMG 與發布關卡

CI 重用該次 Release App 打包，驗證內嵌 dylib、ARM64、Mach-O 最低版本、ad-hoc 簽章與 DMG checksum。從 Actions 對應執行紀錄下載 `MacRemoteViewer-arm64-preview` artifact（保留 14 天）。這不是正式 GitHub Release，也未經 Apple 公證。依賴版本與 SDK 資訊記錄在 `native-build.json`。

Swift Core 的 macOS 14 設定不代表打包後 App 支援 macOS 14。打包工具會將 ARM64 Mach-O 宣告的最高最低版本寫回 Info.plist；仍須在乾淨的目標 macOS 實機驗證，才能正式宣告支援版本。

正式發布前須完成第三方授權審查及 PVE 實機測試，再由維護者於 main 手動執行 Draft Release workflow。此 workflow 只建立草稿，不公開發布。

### 發布前實機回歸驗證

請依 [實機驗證清單](docs/runtime-validation.md) 記錄結果。CI 成功僅代表自動測試及打包驗證，不代表已通過 PVE、輸入擷取或效能實測。

### SBOM 與二進位來源

預覽 DMG 內含 `bom.json`（CycloneDX 1.6），CI 另上傳同一份 `*.bom.json` 與 SHA-256。清單以最終 ad-hoc 簽署後的 Mach-O 為準，包含 bundle 相對路徑、架構、load commands、rpath 與檔案雜湊；由 Homebrew 複製的檔案另記原始雜湊與實際 Cellar formula／keg 版本（可辨識時）。現成 App 中來源不明的二進位會明確標記，不假定版本。這是二進位物料清單，尚未完整枚舉靜態相依、授權義務、系統函式庫或漏洞；不可視為完整供應鏈證明。`native-build.json` 仍記錄直接版本鎖定及建置環境。正式發布流程要求 SBOM 與校驗檔一併存在。

CI 另外使用固定 CycloneDX Schema revision 驗證 SBOM 與簽署後 App 內所有 Mach-O 的檔案雜湊，並核對每個實際內嵌 Homebrew keg 的版本、安裝收據及打包前來源雜湊。`*.dependency-audit.json` 記錄 OSV Homebrew advisory IDs、覆蓋狀態和時間；`*.notices.zip` 收集實際 keg 的授權候選文字及雜湊，缺漏仍需人工處理。OSV 無匹配不等於無漏洞，API 故障／未辨識 tap 不算掃描完成。預覽可保留，但建立發布草稿須完整查詢並人工審查漏洞、授權及實機測試。這些檔案不是完整的傳遞依賴重建鎖或授權合規證明。


## 授權

本專案維護者有權授權的原創程式碼採用 **GNU General Public License v3.0 only（SPDX: GPL-3.0-only）**，完整條款見 [LICENSE](LICENSE)。第三方程式碼與函式庫維持其各自授權及著作權聲明，詳見 [ThirdPartyNotices/NOTICE.md](ThirdPartyNotices/NOTICE.md)。GPL-3.0 不替代第三方散布義務，也不表示所有候選安裝檔已可發布。
