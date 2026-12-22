# 遠端顯示修復整合：可驗收工作清單

- 從 `main` 隔離一個 Draft PR；重用 #4 的簽署 Windows 驅動策略、#5 的診斷收據及 #6 上機核對過的 Kali watcher。不移入 MCP，不修改原分支。
- 共用 Viewer UI：要求、Guest 實際尺寸、SPICE Agent 能力、本機是否排入。普通 `.vv` 僅供診斷與本機 ZIP。另開 PVE HTTPS 管理連線才能產生單一、限時、明確確認的修復動作。
- 管理身份：PVE VM UUID/顯卡/OS/未切換 Viewer tab generation；Windows 前後核對相容簽署驅動，Kali 另核對活動桌面 logind/boot/session/具身分 Agent，安裝前降為同一桌面使用者，不寫系統服務、避免重送，不重開機。唯讀或拒絕不報成功。
- Linux 和 Windows 備援 ZIP 帶 source commit、文件校驗碼及 GPL，附於簽署 Mac 包；不重新散布供應商驅動。不更動信任政策，不安裝到使用者機器。
- 測試：Swift mocks 實證一次 QGA 寫入及錨定確認；Linux 解析器、權限和封包；Windows 原生 check-only 拒絕不符合條件的 runner；Apple Silicon CI 載入簽署 DMG 副本，以普通 `.vv` fixture 掛載 UI 並核對兩個 ZIP。不接觸真實 PVE。既有 Windows 898×884 仍未驗證通過。
- 完成後只開 Draft PR 和 CI，不合併、部署、發行或修改任何真實 VM。
