# Mac Remote Viewer：MCP 安裝與使用

MCP 讓同一台 Mac 的 AI 客戶端查看工作階段、解析度、Agent 與近期事件。**本機 MCP 診斷**和**允許 MCP 操作**是兩個不同開關，預設都關閉。只想請 AI 排查問題，不必開操作權限。

## 1. 下載與安裝

1. 到 [Draft PR #3 → Checks](https://github.com/jason22432150/macOS-Remote-Viewer/pull/3/checks)，打開最新、成功且對應該 PR 提交的 CI。登入 GitHub 後，在該流程底部的 **Artifacts** 下載 `MacRemoteViewer-arm64-preview`。測試產物有期限。舊 Alpha 2 不含 MCP；早期 MCP 測試包可能只有 6 個唯讀工具。
2. 解壓 ZIP，找到 DMG 及相鄰的 `.dmg.sha256`。在這兩個檔案所在的目錄執行下列指令；實際檔名若不同，要跟著改。

   ```bash
   shasum -a 256 -c MacRemoteViewer-0.1.0-arm64.dmg.sha256
   hdiutil verify MacRemoteViewer-0.1.0-arm64.dmg
   ```

   應看到 `OK` 和 `is VALID`。校驗失敗請從同一個成功的 CI 重新下載，不要執行。
3. 這是 **Apple Silicon ARM64、非正式 Release** 的測試包。打開 DMG，把 **Mac Remote Viewer.app** 拖到「應用程式」。不要為測試版全域關閉 macOS 安全保護。若保留舊版並把新 App 改名或放在其他位置，後面所有 `command` 都要改成實際路徑。
4. 在 Terminal 確認可執行檔位置。不要把客戶端指到 DMG 的暫時路徑或只指到 `.app` 資料夾。

   ```bash
   test -x "/Applications/Mac Remote Viewer.app/Contents/MacOS/Mac Remote Viewer" && echo "App 路徑正確"
   ```

## 2. 啟用 App 權限

- 打開 **Mac Remote Viewer → 設定 → 診斷 → 本機 MCP 診斷**。此偏好會保留，但 App 必須正在執行；停用、退出或資料過舊就不提供。
- 需要操作時，才手動打開 **允許 MCP 操作**。它只在本次 App 執行有效，退出 App 或關閉第一個開關便清除。單獨關閉操作權限不妨礙唯讀診斷。
- 送操作前把 **遠端工作區視窗**切到前景並選好目標分頁。設定視窗、背景分頁、其他 App 都不能代替它。切換分頁或離開前景會讓尚未通過的本機批准失效。

## 3. 選一個本機 AI 客戶端設定

也可以直接在新版 App 的 **設定 → 診斷 → MCP 安裝教學** 選 Codex、Cursor 或 Claude。按「複製」可取得包含目前 App 實際路徑的範例。不會替你修改客戶端設定。

所有方式都直接執行 App 裡的可執行檔，傳入單一參數 `--mcp`。不用 API Key、網址或 `open -a`。請在 **同一台 Mac、同一個 macOS 使用者**的本機客戶端執行，不要在 SSH 遠端、容器、雲端 Agent 或另一台電腦套用此路徑。

### Codex CLI 或本機 Codex

依 [Codex MCP 官方文件](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)，用指令建立設定，或改用手動 TOML，擇一即可：

```bash
codex mcp add mac_remote_viewer -- "/Applications/Mac Remote Viewer.app/Contents/MacOS/Mac Remote Viewer" --mcp
codex mcp list
codex mcp get mac_remote_viewer
```

手動方式：在本機 `~/.codex/config.toml` 加入下列區塊，不要重複建立同名伺服器：

```toml
[mcp_servers.mac_remote_viewer]
command = "/Applications/Mac Remote Viewer.app/Contents/MacOS/Mac Remote Viewer"
args = ["--mcp"]
```

重新開啟本機 Codex 工作階段。清單看到伺服器只代表已登記；還要再呼叫 `get_app_info` 和 `list_sessions` 確認工具連得上。

### Claude Code

在要使用 MCP 的本機專案，依 [Claude Code MCP 官方文件](https://code.claude.com/docs/en/mcp) 執行：

```bash
claude mcp add --transport stdio --scope local mac-remote-viewer -- "/Applications/Mac Remote Viewer.app/Contents/MacOS/Mac Remote Viewer" --mcp
claude mcp list
```

重新啟動專案的 Claude Code，或輸入 `/mcp` 看工具狀態。

### Claude Desktop 或 Cursor

- **Claude Desktop**：Settings → Developer → Edit Config，macOS 設定檔通常是 `~/Library/Application Support/Claude/claude_desktop_config.json`。合併下列 JSON，再完整退出重開。參考 [本機 MCP 指南](https://modelcontextprotocol.io/docs/2026-07-28/develop/connect-local-servers)。
- **Cursor**：依 [Cursor 官方指南](https://cursor.com/zh-Hant/guides/coding-agent-mcp)，把同一段 JSON 加到 `~/.cursor/mcp.json`（本機全域），或加到專案的 `.cursor/mcp.json`（只供單一專案）。重新載入本機視窗、看 MCP 清單。不要把含本機絕對路徑的設定推到共用 Repo。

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

不要覆蓋其他 MCP。已驗證真實本機 Codex 能列出工具；Claude Code、Claude Desktop、Cursor 設定依官方文件提供，未實測這三個客戶端。

## 4. 用範例驗證

**先只診斷**。可以對 AI 說：

> 只用 Mac Remote Viewer 的 MCP 工具，不要變更任何設定。先查 get_app_info 和 list_sessions，再用 get_resolution_status 和 diagnose_session，分開說明要求尺寸、遠端回報尺寸、Agent 能力和下一步。

`get_app_info` 的 `diagnostics` 應為 `live`，`operations_enabled` 預設是 `false`。唯讀工具共 6 個：`get_app_info`、`list_sessions`、`get_connection_status`、`get_resolution_status`、`get_recent_events`、`diagnose_session`。針對分頁的工具需從清單取得 `session_id`，不是主機名稱或檔名。若 `requested` 是 `1920×1080`、`guest_reported` 還是 `1280×720`，後者才是遠端最後回報的尺寸。首幀是否顯示是另一項狀態。

**要測試操作**。請先開操作開關、切回遠端工作區、選好分頁。例如：「只對目前分頁要求固定 1920×1080，我會在 Mac Remote Viewer 看到尺寸後再確認。」每個請求都需 `session_id` 與新 UUID `request_id`；不能在聊天中回「好」當作 App 批准。

| 工具 | 功能 | App 要逐次確認 |
| --- | --- | --- |
| `retry_resolution` | 重送既有的解析度一次，不重開自動重試 | 否，須已啟用操作 |
| `release_input` | 釋放目前分頁的滑鼠和鍵盤擷取 | 否，須已啟用操作 |
| `set_resolution` | `fixed` + `width`、`height`（合規偶數），或 `match_window`，只改這個工作階段 | 是 |
| `disconnect_session` | 正常中斷目前分頁、保留分頁，不重啟或關機 VM | 是 |
| `request_reconnect` | 失敗或中斷的分頁才可使用。打開選擇器，讓你手動選新下載的 `.vv` | 是 |

選「取消」、切換分頁、離開前景或逾時都不執行。回覆 `submitted` 表示已送出，**不表示遠端已套用**；再查 `get_resolution_status`。回覆 `picker_opened` 表示已開檔案選擇器，**不表示已重連**。

## 5. 排查、停用及移除

| 狀況 | 怎麼排查 |
| --- | --- |
| 沒有工具或工具無法啟動 | 確認不是舊測試包、路徑要指到 App 內的二進位檔。終端機指令要用引號包住含空白的完整路徑；配置裡 `--mcp` 必須和 command 分開。重新啟動客戶端。 |
| `diagnostics_unavailable` 或 `unavailable` | 確認同一台 Mac、同帳號，App 開著且診斷已開。資料過舊也會拒絕讀取。 |
| `operations_unavailable` | App 可能已重啟；要手動開啟第二個開關。 |
| `not_foreground` / `stale_target` | 切回遠端工作區、選擇分頁並重新從清單取得 ID。不要在 Settings 或其他 App 底下送操作。 |
| `busy` / `rate_limited` / `expired` | 先查目前狀態，不要連續重送。 |

要暫停請直接關掉 App 開關。要移除客戶端設定：Codex 用 `codex mcp remove mac_remote_viewer`；Claude Code 在原專案用 `claude mcp remove mac-remote-viewer --scope local`；Claude Desktop 或 Cursor 刪除 JSON 裡的 `mac-remote-viewer` 項再重開。不必刪除其他 MCP 或一般連線設定。

**隱私**：只有本機 stdio 和同一 macOS 使用者的私有 Unix socket。App 沒有輸出帳密、主機/IP、票證、剪貼簿、截圖、原始日誌或 `.vv` 內容，也不把 MCP 快照寫進磁碟。不過 AI 客戶端可能把工具回覆傳給它使用的雲端模型；只在信任的客戶端／服務中啟用。

### 解析度送出證據（診斷測試版）

新版回覆 `delivery`，區分 `requested`（App 要求）、`waitingDisplay`（尚無畫面通道）、`queued`（Spice-GTK 已排入本機傳輸）、`rejected`（本機未排入）、`guestReportedTarget`（遠端回報同尺寸）。`queued` 不是遠端收件確認；即使客體手動切換到同尺寸，也可能出現 `guestReportedTarget`。可查看送出當下的 Agent 能力、monitor / display channel 編號和本機拒絕分類。兩個尺寸以及事件都不包含連線位址或票證。
