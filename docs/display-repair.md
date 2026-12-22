# 遠端顯示修復 / Remote Display Repair

在 Viewer 的工具列點「遠端顯示修復」，先比對要求、Guest 實際回報和 SPICE Agent。即使客戶端已把要求排入傳送，也不表示 Guest 採用。普通 `.vv` 只有診斷和 Guest 本機備援，不會得到管理權。從「檔案」另開受管 PVE 連線才能在確認目標後使用一鍵修復。

## 備援安裝 / Run inside the guest

從相同 CI 的 `MacRemoteViewer-GuestRepair-kits` 下載 ZIP 和 `.sha256`。確認外部校驗碼、檔內 `manifest.json` 的 `sourceCommit` 和各檔案校驗碼。本工具是測試版原始碼腳本，不包含第三方驅動，勿略過 Windows 執行原則或簽章限制。

- **Windows 10 x64 QXL / Windows 11 x64 VirtIO GPU DOD**：掛載 `Official-Windows-Media.md` 所列相容的官方唯讀 ISO。在 Guest PowerShell 執行 `.\Repair-Display.ps1` 只檢查；若可安裝，從本機系統管理員的 PowerShell 執行 `.\Repair-Display.ps1 -Install`，輸入 `INSTALL` 才會安裝。需要選用的 VioGpuSrv 時，重新檢查後，另用 `.\Repair-Display.ps1 -InstallService` 並輸入 `SERVICE`；不會用這個指令安裝或升級其他產品。Windows 兩項操作都不會重開機。若現行政策不允許未簽工具，改用官方媒體及 Windows 裝置管理員。`Get-FileHash` 可核對 ZIP SHA-256。
- **Kali、本機 Xfce/X11、唯一 QXL 輸出**：對 ZIP 執行 `sha256sum -c MacRemoteViewer-GuestRepair-Kali-X11.zip.sha256`，解壓後在既有桌面終端機執行 `python3 install_qxl_preferred.py --check`；確認環境後以原桌面使用者執行 `python3 install_qxl_preferred.py --install --yes`。這只設定下次登入，不立即改解析度；要現在啟動，從同一桌面執行 `~/.local/libexec/mrv-qxl-display-repair/watch`。先停止正在執行的 watcher 再執行 `python3 install_qxl_preferred.py --uninstall --yes`。不要用 sudo，也不要在同一桌面並行跑自裝的 watcher。既有非本工具的同名啟動檔不會被覆蓋。
- **Kali 不裝 helper 的暫時做法**：先用 `xrandr --query` 查到唯一 QXL 輸出，核對 `+` 是 Viewer 剛要求的尺寸，才對正確輸出執行 `xrandr --output Virtual-1 --preferred`。不要照抄不一樣的輸出名稱或改用 `--auto`。

## 管理權限與驗證

使用 Mac 信任的 PVE HTTPS，只授權一台 VM 的非 root、限期、分權 Token，至少 `VM.Audit`、`VM.Console` 及 QEMU Guest Agent 的 `VM.GuestAgent.Unrestricted`。最後一項在 PVE 本身有廣泛 Guest 權限，並非只限本工具；不符合管理政策就使用 Guest 本機備援。確認目標、OS、顯卡與權限後才修復；不更改 VM 設定或重開機。

完成安裝不代表解析度正常。先確認驅動或登入啟動狀態，然後在 Viewer 請求兩個不同且受支援的尺寸，逐一核對 Guest 實際回報。Kali 只驗證過單輸出 Xfce/X11 和關閉 Retina 的情境；Windows VirtIO 曾人工驗證 1920×956，但 898×884 未套用。這些觀察不代表新版一鍵修復已通過實機驗收。
