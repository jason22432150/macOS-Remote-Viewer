# Windows QXL 顯示驅動：先查原因，再安裝

**看到 1024×768 不代表缺驅動。** 在 Windows 的「裝置管理員 → 顯示卡」查看正在使用的裝置、驅動提供者與版本。如果已經是正常運作的 Red Hat QXL，請先查 Windows 的 SPICE guest agent（vdagent）以及 Viewer 送出的解析度是否真的被 Guest 套用。QEMU Guest Agent 和 SPICE guest agent 用途不同，前者用於本功能，後者協助動態調整解析度。這個按鈕不會更改 VM 的顯卡或保證能修好解析度。

## 一次性準備

1. 準備備用的 PVE 主控台。確認目標是 **Proxmox VE（本整合依 9.x API）、Windows 用戶端 x64、QXL 顯卡**，且已啟用並在 Windows 執行 QEMU Guest Agent。需設定可由 Guest 讀出的 SMBIOS UUID。沒有符合的硬體，不要為了讓按鈕亮起就更換正在使用的顯示卡。
2. 準備本機信任的 PVE HTTPS 網址（主機名稱要符合憑證）。建立**非 root** 專用帳號及啟用權限分離的 API Token；在 **/vms/你的VMID** 僅授予 `VM.Audit`、`VM.Console`、`VM.GuestAgent.Unrestricted`。帳號及權限分離 Token 都必須具備這些權限。最後一項是 PVE 對 guest-exec 要求的廣泛 Guest 管理權，**不是只能裝驅動**；勿授權整個叢集。可設定 Token 到期並於用完撤銷。若管理政策不允許此權限，改用下方手動方法。
3. 在 Mac 從 [SPICE 官方下載頁](https://www.spice-space.org/download.html) 取得 [0.21 no-MSIs ZIP](https://www.spice-space.org/download/windows/qxl-wddm-dod/qxl-wddm-dod-0.21/spice-qxl-wddm-dod-0.21-no-MSIs.zip)。在此專案目錄執行下列指令。程式**只產生 ISO**，不會連線、掛載或安裝；若檔案不符或輸出已存在便停止。

   ```bash
   python3 BuildSupport/prepare-qxl-media.py \
     ~/Downloads/spice-qxl-wddm-dod-0.21-no-MSIs.zip \
     ~/Downloads/QXL-0.21-win-x64.iso
   ```

4. 在 PVE 的 ISO 儲存區上傳產生的 ISO，將它掛在**正確 VM** 的 CD/DVD 光碟機。若已有安裝光碟，請勿未經檢查就卸載或取代它。這是首次準備，App 不會代你變更 PVE 硬體。也可以使用 [Fedora VirtIO Windows 官方光碟](https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/stable-virtio/)；**不是任何版本都適用**。實際讀取 [virtio-win-0.1.302.iso（0.1.302-1）](https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/archive-virtio/virtio-win-0.1.302-1/virtio-win-0.1.302.iso) 的 ISO9660 目錄，`qxldod/w10/amd64` 的 INF、CAT、SYS 三個 SHA-256 均與下表吻合。這張光碟的 `qxldod` **沒有 w11 目錄**。若已經掛載這張光碟，不需另做 ISO；同時出現兩份符合的套件時會停止。

## 首次連線與安裝

1. Viewer 的「檔案 → PVE Windows QXL 管理連線…」。填入 PVE 位址、節點、VM ID、Token ID 及密鑰。可選擇將密鑰存入此 Mac 的鑰匙圈；預設不存。使用獨立的新 SPICE 工作階段：原來匯入的 `.vv` 不會自動取得管理權。產生新 SPICE ticket 可能使尚未使用的舊 ticket 過期。
2. 連線成功後，點工具列「安裝 QXL 驅動…」。先讀取 Guest 來確認 UUID、作業系統、QXL 硬體、現有驅動與唯讀光碟的內容。**到這一步還沒有安裝。** 已裝好或找不到可信套件便不提供安裝。
3. 核對提示中的 PVE、節點和 VM ID。確認後才會以 Windows 原生 PnPUtil 安裝該 INF。顯示可能暫時中斷；**不會自動重新啟動**。它不是整套 VirtIO 工具安裝器，也不會模擬鍵盤操作、修改 Secure Boot 或停用驅動簽章。
4. 若回報「已接受」但未確認啟用，請在裝置管理員檢查；需要重啟時自行安排；逾時、斷線或回應不明則**不會自動重送安裝**。成功的判據是實際 QXL 裝置狀態正常、使用 QxlDod 服務、有效簽署且驅動版本不低於 10.0.0.21000，而不是安裝程式回傳 0。

**不符合資格？** 可以在 Windows 裝置管理員手動核對顯示卡的硬體識別碼，從上述官方來源選適用自己系統的驅動，用「更新驅動程式 → 瀏覽我的電腦」讓 Windows 正常選擇。沒有 QXL 顯卡（如 VirtIO GPU、GPU 直通）不要使用 qxldod。不要略過不可信簽章、忽略 Secure Boot 或強制降版。未測真實 Windows / PVE / Secure Boot 組合，不能把自動測試當成實機驗收。

### 接受的套件

SPICE 0.21 ZIP SHA-256：`78c079c53b84cc0550841a1a8f71b6bb1fbd4caa48682cd9db132524fd9332d9`。其中 `w10/amd64` 的 INF 版本為 `10.0.0.21000`，對應硬體 ID `PCI\VEN_1B36&DEV_0100&SUBSYS_11001AF4`；此為 Windows 10 x64 upstream 套件，**非通用 Windows 11 認證聲明**。目前只開放 Windows 10 x64 用戶端（build 14393–19045）安裝；Windows 11 可以辨識已啟用的 QXL，但不會安裝 w10 套件。Windows Server、ARM、32 位元或多個匹配裝置也不會自動安裝。

| 唯讀光碟檔案 | SHA-256 |
|---|---|
| qxldod.inf | `ce760456db38bc2f4169cd347ee9bd18129440da6d87274e7e3cae4814b07ab3` |
| qxldod.cat | `2d8411beb9c58ea117c34c59cecd2c0f8df0780b13120cbf6e07b966c415ba13` |
| qxldod.sys | `1b2f517044d5349c6e338c8a035274d1a423c129f376208a8702568812bcff8e` |

管理連線只使用 PVE API、系統 HTTPS 信任及固定 guest-exec 操作。沒有通用指令、任意網址、MCP 安裝介面、外部遙測或自動升級。參考：[PVE Agent API 實作](https://github.com/proxmox/qemu-server/blob/master/src/PVE/API2/Qemu/Agent.pm)、[QEMU Guest Agent 介面](https://www.qemu.org/docs/master/interop/qemu-ga-ref.html)、[Microsoft PnPUtil 說明](https://learn.microsoft.com/en-us/windows-hardware/drivers/devtest/pnputil-command-syntax)。
