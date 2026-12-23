import Foundation

/// 介面字串鍵。兩種語言都必須提供翻譯，缺少時測試會失敗。
public enum L10nKey: String, CaseIterable, Sendable {
    case welcomeSubtitle
    case openVV
    case openVVEllipsis
    case welcomeLimitation
    case close
    case ctrlAltDel
    case fullscreen
    case connectingEllipsis
    case disconnected
    case back
    case openNewVV
    case statusIdle
    case statusParsing
    case statusConnecting
    case statusConnected
    case firstFrame
    case waitingFirstFrame
    case firstFrameDelayed
    case relativeMouseOn
    case relativeMouseOff
    case relativeMouseHelp
    case mouseReleaseShortcut
    case mouseReleaseUnsupported
    case mouseReleaseRecovery
    case statusDisconnecting
    case statusDisconnected
    case statusFailed
    case statusRemoteIP
    case noGuestAgent
    case cannotAdjustResolution
    case guestDidNotApplyResolution
    case resolutionDelivery
    case resolutionLocalOnly
    case resolutionWaitingDisplay
    case resolutionQueued
    case resolutionLocalRejected
    case resolutionGuestReportedTarget
    case resolutionMissingMain
    case resolutionAgentAtDispatchDisconnected
    case resolutionQueueRejected
    case resolutionDeliveryUnconfirmed
    case clipboardUnavailable
    case ignoredFields
    case ignoredFieldCount
    case menuSession
    case sendCtrlAltDel
    case releasePointer
    case chooseVVMessage
    case chooseRecoveryVVMessage
    case freshConnectionHint
    case settingsMouse
    case showLocalCursor
    case showLocalCursorHelp
    case settingsLanguage
    case settingsConnectionFile
    case settingsDisplay
    case settingsDiagnostics
    case localMCPDiagnostics
    case localMCPDiagnosticsHelp
    case localMCPDiagnosticsUnavailable
    case mcpGuideTitle
    case mcpGuideIntro
    case mcpGuideClient
    case mcpGuideCodexSteps
    case mcpGuideCursorSteps
    case mcpGuideClaudeSteps
    case mcpGuidePrivacy
    case mcpGuideCopy
    case mcpGuideCopied
    case mcpGuideFull
    case mcpGuideOfficial
    case mcpOperations
    case mcpOperationsHelp
    case mcpApproveTitle
    case mcpApproveTarget
    case mcpApproveFixed
    case mcpApproveMatch
    case mcpApproveDisconnect
    case mcpApproveReconnect
    case mcpApproveCancel
    case mcpApproveAllow
    case scrollDirection
    case scrollNatural
    case horizontalScrollCompatibility
    case horizontalScrollCompatibilityHelp
    case scrollReversed
    case mouseWheelSensitivity
    case mouseWheelSensitivityHelp
    case trackpadScrollSensitivity
    case trackpadScrollSensitivityHelp
    case scrollSensitivitySlow
    case scrollSensitivityFast
    case sideButton4
    case sideButton5
    case sideButtonPreviousPage
    case sideButtonNextPage
    case sideButtonNone
    case sideButtonHelp
    case language
    case deleteVVAfterConnect
    case deleteVVAfterConnectHelp
    case matchResolutionToWindow
    case matchResolutionToWindowHelp
    case commonResolutions
    case nativeDisplayPixels
    case nativeDisplayPixelsHelp
    case resetResolution
    case resetResolutionHelp
    case recordLogs
    case recordLogsHelp
    case openLogFolder
    case clipboardAndResolutionHelp
    case keyboardMode, keyboardOff, keyboardModeHelp, resolutionDetails, resolutionRequest, resolutionActual, agentDisconnected, agentSupportsMonitors, agentNoMonitors
    case keyboardHelp
    case errorFileTooLarge
    case errorInvalidEncoding
    case errorMissingSection
    case errorUnsupportedType
    case errorMissingField
    case errorDuplicateField
    case errorInvalidPort
    case errorPlaintextPort
    case errorInvalidProxy
    case errorInvalidHost
    case errorInvalidConnectionField
    case errorInvalidBoolean
    case errorInvalidCA
    case errorInvalidHotKey
    case errorSourceFileUnavailable
    case errorEngineUnavailable
    case errorCancelled
    case errorNetwork
    case errorDisplayTimeout
    case errorTLS
    case errorAuthenticationRejected
    case errorGuestAgentUnavailable
    case errorDisconnected
    case errorUnknown
}

public enum L10n {
    public static func string(_ key: L10nKey, language: AppLanguage, _ args: CVarArg...) -> String {
        let template = lookup(key, language: language)
        guard !args.isEmpty else { return template }
        return String(format: template, locale: language.locale, arguments: args)
    }

    /// Display the current session's configured shortcut, never a guessed default.
    public static func mouseReleaseInstructions(_ release: HotKeyChord, fullscreen: HotKeyChord,
                                                language: AppLanguage) -> String {
        let shortcut: String
        if release.hasSupportedMacSymbol && release != fullscreen &&
            release != HotKeyChord(command: true, symbol: .character("Q")) {
            shortcut = string(.mouseReleaseShortcut, language: language, release.macDisplayName)
        } else {
            shortcut = string(.mouseReleaseUnsupported, language: language)
        }
        return shortcut + " " + string(.mouseReleaseRecovery, language: language)
    }

    public static func hasTranslation(_ key: L10nKey, language: AppLanguage) -> Bool {
        tables[language]?[key] != nil
    }

    private static func lookup(_ key: L10nKey, language: AppLanguage) -> String {
        if let value = tables[language]?[key] {
            return value
        }
        return tables[.zhHant]?[key] ?? key.rawValue
    }

    private static let tables: [AppLanguage: [L10nKey: String]] = [
        .zhHant: zhHant,
        .english: english
    ]

    private static let zhHant: [L10nKey: String] = [
        .keyboardMode: "遠端鍵盤對應",
        .keyboardOff: "關閉",
        .keyboardModeHelp: "Windows／Linux：僅將 ⌘C、⌘V 轉為 Ctrl+C、Ctrl+V；macOS／關閉：原樣傳送。此設定不會開啟剪貼簿共享。",
        .resolutionDetails: "解析度診斷",
        .resolutionRequest: "最近要求的尺寸",
        .resolutionActual: "遠端回報尺寸",
        .agentDisconnected: "Guest Agent：未連線",
        .agentSupportsMonitors: "Guest Agent：已連線，支援調整解析度",
        .agentNoMonitors: "Guest Agent：已連線，不支援調整解析度",
        .welcomeSubtitle: "雙擊或拖入 PVE 下載的 .vv 連線檔，即可開啟 SPICE 遠端畫面。",
        .openVV: "開啟 .vv",
        .openVVEllipsis: "開啟 .vv…",
        .welcomeLimitation: "第一版僅支援 SPICE + TLS。票證過期時請重新從 PVE 下載，不會自動更新。",
        .close: "關閉",
        .ctrlAltDel: "Ctrl+Alt+Del",
        .fullscreen: "全螢幕",
        .connectingEllipsis: "連線中…",
        .disconnected: "已斷線",
        .back: "返回",
        .openNewVV: "開啟新的 .vv",
        .statusIdle: "待命",
        .statusParsing: "解析連線檔",
        .statusConnecting: "連線中",
        .statusConnected: "已連線",
        .firstFrame: "首幀",
        .waitingFirstFrame: "等待首幀",
        .firstFrameDelayed: "首幀延遲（可切回前景確認）",
        .relativeMouseOn: "相對滑鼠",
        .relativeMouseOff: "絕對滑鼠",
        .relativeMouseHelp: "相對滑鼠：伺服器接受後，點擊遠端畫面擷取游標。切換回絕對滑鼠可解除相對擷取。",
        .mouseReleaseShortcut: "釋放滑鼠／鍵盤：%@。",
        .mouseReleaseUnsupported: "此連線指定的釋放快捷鍵不支援或與其他操作衝突。",
        .mouseReleaseRecovery: "若快捷鍵無效，按 Command + Tab 切換 App，或使用「工作階段 → 釋放滑鼠／鍵盤」。點擊遠端畫面可重新控制。",
        .statusDisconnecting: "中斷中",
        .statusDisconnected: "已斷線",
        .statusFailed: "失敗",
        .statusRemoteIP: "遠端 IP：%@",
        .noGuestAgent: "無 guest agent",
        .cannotAdjustResolution: "無法自動調整解析度",
        .guestDidNotApplyResolution: "遠端未回報要求的解析度",
        .resolutionDelivery: "送出狀態",
        .resolutionLocalOnly: "App 已要求，尚無本機送出回報",
        .resolutionWaitingDisplay: "等待 Display channel",
        .resolutionQueued: "已排入本機 SPICE 佇列；不表示遠端已收到",
        .resolutionLocalRejected: "本機沒有排入傳送佇列",
        .resolutionGuestReportedTarget: "遠端已回報與目標相同的尺寸",
        .resolutionMissingMain: "Main channel 尚未就緒",
        .resolutionAgentAtDispatchDisconnected: "送出時 Guest Agent 未連線",
        .resolutionQueueRejected: "Spice-GTK 拒絕排入佇列",
        .resolutionDeliveryUnconfirmed: "解析度送出未確認",
        .clipboardUnavailable: "剪貼簿不可用",
        .ignoredFields: "忽略未支援欄位：%@",
        .ignoredFieldCount: "忽略 %@ 個未支援欄位",
        .menuSession: "工作階段",
        .sendCtrlAltDel: "傳送 Ctrl+Alt+Del",
        .releasePointer: "釋放滑鼠／鍵盤",
        .chooseVVMessage: "選擇 PVE 下載的 .vv 連線檔",
        .chooseRecoveryVVMessage: "請選擇剛從可信任 PVE 下載的新 .vv 連線檔",
        .freshConnectionHint: "請重新從可信任的 PVE 下載 .vv。開啟後會建立新分頁，保留目前的錯誤或斷線分頁；不會自動重試舊票證。",
        .settingsMouse: "滑鼠",
        .showLocalCursor: "顯示本機游標",
        .showLocalCursorHelp: "預設開啟。關閉時只在擷取的遠端畫面內隱藏 macOS 游標，不影響遠端游標。相對滑鼠擷取時本機游標會停在固定位置。",
        .settingsLanguage: "語言",
        .settingsConnectionFile: "連線檔",
        .settingsDisplay: "畫面",
        .settingsDiagnostics: "診斷",
        .mcpGuideTitle: "MCP 安裝教學",
        .mcpGuideIntro: "先在上方開啟「本機 MCP 診斷」。請用同一台 Mac、同一使用者的本機 AI 客戶端。唯讀診斷不需要操作權限。",
        .mcpGuideClient: "AI 客戶端",
        .mcpGuideCodexSteps: "CLI 與 TOML 擇一。設定後重開本機 Codex，用 codex mcp list 確認登記，再呼叫 get_app_info 和 list_sessions。",
        .mcpGuideCursorSteps: "將 JSON 合併到本機全域或專案設定，保留其他伺服器。重新載入本機 Cursor，再呼叫 get_app_info 和 list_sessions。",
        .mcpGuideClaudeSteps: "Claude Code：在本機專案執行指令，重開後用 /mcp。Claude Desktop：合併 JSON，完整退出再開。接著呼叫 get_app_info 和 list_sessions。",
        .mcpGuidePrivacy: "這裡不會改寫設定。複製會更新本機剪貼簿；若正在共享剪貼簿，遠端也可能收到。AI 客戶端可能將診斷結果傳給模型服務。",
        .mcpGuideCopy: "複製",
        .mcpGuideCopied: "已複製",
        .mcpGuideFull: "完整教學",
        .mcpGuideOfficial: "%@ 官方文件",
        .mcpOperations: "允許 MCP 操作",
        .mcpOperationsHelp: "只對本次 App 執行有效。只允許目前前景分頁；變更解析度、中斷與重連要在此 App 逐次確認。",
        .mcpApproveTitle: "允許這項 MCP 操作？",
        .mcpApproveTarget: "目前選取的第 %@ 個分頁（工作階段 %@）",
        .mcpApproveFixed: "只把此工作階段的解析度改為固定 %@。遠端系統仍可能不套用。",
        .mcpApproveMatch: "切換此工作階段為配合視窗，目前將要求 %@。遠端系統仍可能不套用。",
        .mcpApproveDisconnect: "只中斷此分頁的連線，保留分頁。不會關閉或重啟遠端 VM。",
        .mcpApproveReconnect: "開啟檔案選擇器，讓你手動選新的 .vv。不會重用舊票證或自動重連。",
        .mcpApproveCancel: "取消",
        .mcpApproveAllow: "允許這一次",
        .localMCPDiagnostics: "本機 MCP 診斷",
        .localMCPDiagnosticsHelp: "只讓同一個 macOS 使用者的 MCP 程式讀取工作階段狀態與近期事件。關閉後立即停止分享。不含帳密、主機位址、剪貼簿、畫面或原始日誌。",
        .localMCPDiagnosticsUnavailable: "無法啟動本機診斷。確認沒有其他 App 執行個體後，關閉此選項再重開。",
        .scrollDirection: "滾輪方向",
        .scrollNatural: "與系統相同",
        .horizontalScrollCompatibility: "水平滾輪相容模式",
        .horizontalScrollCompatibilityHelp: "以 Shift＋垂直滾輪模擬主要為水平方向的手勢；預設關閉。遠端應用程式必須支援此快捷操作，並非原生水平滾輪。",
        .scrollReversed: "反向",
        .mouseWheelSensitivity: "滑鼠滾輪靈敏度",
        .mouseWheelSensitivityHelp: "調整傳統滑鼠滾輪（一格一線）送到遠端的幅度。1× 為目前預設。",
        .trackpadScrollSensitivity: "觸控板雙指靈敏度",
        .trackpadScrollSensitivityHelp: "調整觸控板雙指捲動送到遠端的幅度。Magic Mouse 的精準滾動也使用此設定。1× 為目前預設。",
        .scrollSensitivitySlow: "慢",
        .scrollSensitivityFast: "快",
        .sideButton4: "側鍵 4（後方）",
        .sideButton5: "側鍵 5（前方）",
        .sideButtonPreviousPage: "上頁",
        .sideButtonNextPage: "下一頁",
        .sideButtonNone: "無動作",
        .sideButtonHelp: "上頁／下一頁會送到遠端 Alt+←／Alt+→（瀏覽器與檔案總管的上一頁／下一頁）。可對調或停用。",
        .language: "語言",
        .deleteVVAfterConnect: "顯示遠端畫面後刪除 .vv 檔案",
        .deleteVVAfterConnectHelp: "只在連線成功、顯示第一個畫面且 .vv 明確要求 delete-this-file 時，於背景清理。關閉可保留所有連線檔。",
        .matchResolutionToWindow: "依目前視窗大小調整遠端解析度",
        .matchResolutionToWindowHelp: "需要 Guest 的 SPICE Agent 及支援的顯示驅動。如果 Kali／Xfce（QXL、X11）已列出新首選模式，卻沒有套用，可在 Guest 執行 xrandr --output Virtual-1 --preferred（先確認輸出名稱）。未套用時 App 會提示，並保留本機縮放。",
        .commonResolutions: "常用解析度",
        .nativeDisplayPixels: "使用 Retina 原生像素",
        .nativeDisplayPixelsHelp: "只在視窗大小同步模式生效。Retina 2× 可能增加約四倍畫面像素，耗用更多頻寬與 GPU 資源。",
        .resetResolution: "重設解析度",
        .resetResolutionHelp: "恢復為依目前應用程式視窗大小自動調整。",
        .recordLogs: "紀錄 log",
        .recordLogsHelp: "寫入已遮蔽機密的診斷檔。不會記錄票證、原始 .vv 或剪貼簿內容。",
        .openLogFolder: "打開 log 資料夾",
        .clipboardAndResolutionHelp: "連線後由 SPICE vdagent 自動同步剪貼簿。Guest 需安裝 spice-vdagent。",
        .keyboardHelp: "部分鍵盤的 F11 需要搭配 Fn。釋放游標預設為 Control + Option + R。Command 會送成遠端 Super／Windows 鍵；Linux 終端機通常使用 Control + Shift + V 貼上。",
        .errorFileTooLarge: "連線檔太大，已拒絕解析。",
        .errorInvalidEncoding: "連線檔不是有效的 UTF-8 文字，或包含不允許的 NUL 字元。",
        .errorMissingSection: "連線檔缺少 [virt-viewer] 區段。",
        .errorUnsupportedType: "第一版只支援 type=spice 的連線檔。",
        .errorMissingField: "連線檔缺少必要欄位：%@。",
        .errorDuplicateField: "連線檔含有重複的必要欄位：%@。",
        .errorInvalidPort: "tls-port 必須是 1 到 65535 的整數。",
        .errorPlaintextPort: "此連線檔沒有 tls-port。第一版不會改走明文 port。",
        .errorInvalidProxy: "proxy 必須是有效的 http 或 https CONNECT 端點，不可包含路徑、查詢或控制字元。",
        .errorInvalidHost: "host 必須是有效的主機名稱、IP 位址或 SPICE 代理票證，不可含空白或控制字元。",
        .errorInvalidConnectionField: "票證或憑證主體欄位為空白或包含不允許的控制字元。",
        .errorInvalidBoolean: "布林欄位只接受 0 或 1。",
        .errorInvalidCA: "ca 憑證資料格式無效。",
        .errorInvalidHotKey: "快捷鍵格式無法辨識。",
        .errorSourceFileUnavailable: "無法讀取連線檔。",
        .errorEngineUnavailable: "SPICE 引擎尚未連結。Parser 與 UI 可用，但還不能連到 PVE；需要 UTM 相容的 spice-gtk／GStreamer 靜態依賴。",
        .errorCancelled: "連線已取消。",
        .errorNetwork: "無法經由 proxy 或網路連到遠端。",
        .errorDisplayTimeout: "已建立連線，但遠端畫面通道未在期限內提供有效畫面尺寸。請重新下載連線檔再試。",
        .errorTLS: "TLS 驗證失敗。請從可信任的 PVE 重新下載連線檔，並確認憑證與 host-subject 正確。不要略過驗證。",
        .errorAuthenticationRejected: "票證已失效或被拒絕。請重新從 PVE 下載連線檔；本 App 不會自動更新票證。",
        .errorGuestAgentUnavailable: "Guest agent 不可用，畫面與輸入仍可使用，但剪貼簿已停用。",
        .errorDisconnected: "遠端連線已中斷。",
        .errorUnknown: "連線失敗。"
    ]

    private static let english: [L10nKey: String] = [
        .keyboardMode: "Guest keyboard mapping",
        .keyboardOff: "Off",
        .keyboardModeHelp: "Windows/Linux: only ⌘C and ⌘V become Ctrl+C and Ctrl+V. macOS/Off: pass through unchanged. This does not enable clipboard sharing.",
        .resolutionDetails: "Resolution details",
        .resolutionRequest: "Last requested size",
        .resolutionActual: "Reported guest size",
        .agentDisconnected: "Guest agent: disconnected",
        .agentSupportsMonitors: "Guest agent: connected; monitor configuration supported",
        .agentNoMonitors: "Guest agent: connected; monitor configuration unsupported",
        .welcomeSubtitle: "Double-click or drop a .vv file downloaded from PVE to open the SPICE session.",
        .openVV: "Open .vv",
        .openVVEllipsis: "Open .vv…",
        .welcomeLimitation: "The first release only supports SPICE over TLS. Download a new file from PVE when the ticket expires; this app will not refresh tickets.",
        .close: "Close",
        .ctrlAltDel: "Ctrl+Alt+Del",
        .fullscreen: "Full Screen",
        .connectingEllipsis: "Connecting…",
        .disconnected: "Disconnected",
        .back: "Back",
        .openNewVV: "Open a new .vv",
        .statusIdle: "Idle",
        .statusParsing: "Parsing connection file",
        .statusConnecting: "Connecting",
        .statusConnected: "Connected",
        .firstFrame: "First frame",
        .waitingFirstFrame: "Waiting for first frame",
        .firstFrameDelayed: "First frame delayed (check foreground)",
        .relativeMouseOn: "Relative mouse",
        .relativeMouseOff: "Absolute mouse",
        .relativeMouseHelp: "Relative mouse: click the remote display to capture after the server accepts the request. Switch back to absolute mouse to end relative capture.",
        .mouseReleaseShortcut: "Release mouse and keyboard: %@.",
        .mouseReleaseUnsupported: "The configured release shortcut is unsupported or conflicts with another action.",
        .mouseReleaseRecovery: "If the shortcut does not work, switch apps with Command + Tab, or choose Session → Release mouse and keyboard. Click the remote display to regain control.",
        .statusDisconnecting: "Disconnecting",
        .statusDisconnected: "Disconnected",
        .statusFailed: "Failed",
        .statusRemoteIP: "Remote IP: %@",
        .noGuestAgent: "No guest agent",
        .cannotAdjustResolution: "Cannot resize guest display",
        .guestDidNotApplyResolution: "Guest did not report the requested size",
        .resolutionDelivery: "Delivery status",
        .resolutionLocalOnly: "Requested by App; no local dispatch receipt",
        .resolutionWaitingDisplay: "Waiting for the display channel",
        .resolutionQueued: "Queued by local SPICE; delivery to the guest is not confirmed",
        .resolutionLocalRejected: "Not queued by local SPICE",
        .resolutionGuestReportedTarget: "Guest reported the target size",
        .resolutionMissingMain: "Main channel unavailable",
        .resolutionAgentAtDispatchDisconnected: "Guest Agent disconnected at dispatch",
        .resolutionQueueRejected: "Spice-GTK declined to queue",
        .resolutionDeliveryUnconfirmed: "Resolution dispatch unconfirmed",
        .clipboardUnavailable: "Clipboard unavailable",
        .ignoredFields: "Ignoring unsupported fields: %@",
        .ignoredFieldCount: "Ignoring %@ unsupported fields",
        .menuSession: "Session",
        .sendCtrlAltDel: "Send Ctrl+Alt+Del",
        .releasePointer: "Release mouse and keyboard",
        .chooseVVMessage: "Choose a .vv connection file downloaded from PVE",
        .chooseRecoveryVVMessage: "Choose a newly downloaded .vv file from your trusted PVE server",
        .freshConnectionHint: "Download a fresh .vv from your trusted PVE server. Opening it creates a new tab and keeps this failed or disconnected tab; the old ticket is not retried automatically.",
        .settingsMouse: "Mouse",
        .showLocalCursor: "Show local cursor",
        .showLocalCursorHelp: "On by default. When off, hide the macOS cursor only over a captured remote display; the guest cursor is unchanged. The local cursor stays stationary during relative capture.",
        .settingsLanguage: "Language",
        .settingsConnectionFile: "Connection file",
        .settingsDisplay: "Display",
        .settingsDiagnostics: "Diagnostics",
        .mcpGuideTitle: "MCP Setup Guide",
        .mcpGuideIntro: "Enable Local MCP Diagnostics above. Use your local AI client on the same Mac as the same user. Read-only diagnostics do not need operation permissions.",
        .mcpGuideClient: "AI Client",
        .mcpGuideCodexSteps: "Choose CLI or TOML. Restart local Codex, run codex mcp list to confirm registration, then call get_app_info and list_sessions.",
        .mcpGuideCursorSteps: "Merge the JSON into local global or project config without replacing other servers. Reload the local Cursor window, then call get_app_info and list_sessions.",
        .mcpGuideClaudeSteps: "Claude Code: run the command in your local project, restart and check /mcp. Claude Desktop: merge the JSON and fully quit and reopen. Then call get_app_info and list_sessions.",
        .mcpGuidePrivacy: "Copy does not edit settings. It updates the Mac clipboard, which may be shared with a connected guest. Your AI client may send diagnostic results to its model provider.",
        .mcpGuideCopy: "Copy",
        .mcpGuideCopied: "Copied",
        .mcpGuideFull: "Full guide",
        .mcpGuideOfficial: "%@ docs",
        .mcpOperations: "Allow MCP Operations",
        .mcpOperationsHelp: "Applies only until this App quits. Only the current foreground tab is eligible. Resize changes, disconnect and reconnect each require confirmation in this App.",
        .mcpApproveTitle: "Allow this MCP operation?",
        .mcpApproveTarget: "Current tab %@ (session %@)",
        .mcpApproveFixed: "Request a fixed %@ resolution for this session only. The guest may not apply it.",
        .mcpApproveMatch: "Match the window for this session, currently %@. The guest may not apply it.",
        .mcpApproveDisconnect: "Disconnect this tab only and keep the tab. The remote VM will not be shut down or restarted.",
        .mcpApproveReconnect: "Open a picker for you to choose a fresh .vv. Earlier tickets are never reused, and no reconnect happens automatically.",
        .mcpApproveCancel: "Cancel",
        .mcpApproveAllow: "Allow Once",
        .localMCPDiagnostics: "Local MCP Diagnostics",
        .localMCPDiagnosticsHelp: "Allow MCP clients under your macOS user to read session status and recent events. Turning it off stops sharing. No credentials, host addresses, clipboard, screenshots, or raw logs.",
        .localMCPDiagnosticsUnavailable: "Cannot start local diagnostics. Check for another App instance, then turn the setting off and back on.",
        .scrollDirection: "Scroll wheel direction",
        .scrollNatural: "Match system",
        .horizontalScrollCompatibility: "Horizontal scroll compatibility",
        .horizontalScrollCompatibilityHelp: "Emulate mainly horizontal gestures with Shift+vertical wheel; off by default. Requires guest app support and is not native horizontal scrolling.",
        .scrollReversed: "Reversed",
        .mouseWheelSensitivity: "Mouse wheel sensitivity",
        .mouseWheelSensitivityHelp: "Scales traditional mouse-wheel notches sent to the guest. 1× is the current default.",
        .trackpadScrollSensitivity: "Trackpad two-finger sensitivity",
        .trackpadScrollSensitivityHelp: "Scales two-finger trackpad scrolling sent to the guest. Precise Magic Mouse scrolling uses this setting too. 1× is the current default.",
        .scrollSensitivitySlow: "Slow",
        .scrollSensitivityFast: "Fast",
        .sideButton4: "Side button 4 (back)",
        .sideButton5: "Side button 5 (forward)",
        .sideButtonPreviousPage: "Previous page",
        .sideButtonNextPage: "Next page",
        .sideButtonNone: "Do nothing",
        .sideButtonHelp: "Previous/next page send Alt+Left/Alt+Right to the guest (browser and file-explorer navigation). You can swap or disable them.",
        .language: "Language",
        .deleteVVAfterConnect: "Delete the .vv file after the first remote frame",
        .deleteVVAfterConnectHelp: "Cleans up in the background only after connecting and displaying the first frame, when the .vv file explicitly requests deletion. Turn off to keep all files.",
        .matchResolutionToWindow: "Match guest resolution to the current window size",
        .matchResolutionToWindowHelp: "Requires a guest SPICE agent and a supported display driver. If Kali/Xfce (QXL, X11) lists the requested size as preferred but does not apply it, run xrandr --output Virtual-1 --preferred in the guest after checking the output name. When the guest size does not match, the app shows a hint and continues local scaling.",
        .commonResolutions: "Common resolutions",
        .nativeDisplayPixels: "Use native Retina pixels",
        .nativeDisplayPixelsHelp: "Applies only when matching the window size. Retina 2× may quadruple framebuffer pixels and increase bandwidth and GPU use.",
        .resetResolution: "Reset resolution",
        .resetResolutionHelp: "Restore automatic matching to the current app window size.",
        .recordLogs: "Record logs",
        .recordLogsHelp: "Writes sanitized diagnostics to files. Tickets, raw .vv contents, and clipboard data are never recorded.",
        .openLogFolder: "Open log folder",
        .clipboardAndResolutionHelp: "Clipboard is synced automatically by SPICE vdagent after connecting. The guest needs spice-vdagent.",
        .keyboardHelp: "Some keyboards need Fn for F11. The default cursor-release shortcut is Control + Option + R. Command maps to guest Super/Windows; Linux terminals usually paste with Control + Shift + V.",
        .errorFileTooLarge: "The connection file is too large and was not parsed.",
        .errorInvalidEncoding: "The connection file is not valid UTF-8 text or contains a forbidden NUL character.",
        .errorMissingSection: "The connection file is missing the [virt-viewer] section.",
        .errorUnsupportedType: "The first release only supports connection files with type=spice.",
        .errorMissingField: "The connection file is missing a required field: %@.",
        .errorDuplicateField: "The connection file has a duplicated required field: %@.",
        .errorInvalidPort: "tls-port must be an integer from 1 to 65535.",
        .errorPlaintextPort: "This connection file has no tls-port. The first release will not fall back to a plaintext port.",
        .errorInvalidProxy: "proxy must be a valid http or https CONNECT endpoint without a path, query or control characters.",
        .errorInvalidHost: "host must be a hostname, IP address or SPICE proxy ticket without whitespace or control characters.",
        .errorInvalidConnectionField: "The ticket or certificate subject is empty or contains forbidden control characters.",
        .errorInvalidBoolean: "Boolean fields only accept 0 or 1.",
        .errorInvalidCA: "The ca certificate data is invalid.",
        .errorInvalidHotKey: "The hotkey format is not recognized.",
        .errorSourceFileUnavailable: "The connection file could not be read.",
        .errorEngineUnavailable: "The SPICE engine is not linked. Parsing and the UI work, but PVE connections need UTM-compatible spice-gtk/GStreamer static dependencies.",
        .errorCancelled: "The connection was cancelled.",
        .errorNetwork: "Could not reach the remote session through the proxy or network.",
        .errorDisplayTimeout: "Connected, but the remote display channel did not provide valid dimensions in time. Download a new connection file and retry.",
        .errorTLS: "TLS verification failed. Download a new connection file from your trusted PVE server and verify its certificate and host-subject. Do not bypass verification.",
        .errorAuthenticationRejected: "The ticket was rejected or has expired. Download a new connection file from PVE; this app will not refresh tickets.",
        .errorGuestAgentUnavailable: "The guest agent is unavailable. Display and input still work, but the clipboard is disabled.",
        .errorDisconnected: "The remote connection was lost.",
        .errorUnknown: "The connection failed."
    ]
}
