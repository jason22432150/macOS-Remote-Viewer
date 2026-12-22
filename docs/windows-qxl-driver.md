# Windows QXL / VirtIO GPU 顯示驅動：先查原因，再安裝

**畫面卡在 1024×768 或 1280×800 不代表一定缺驅動。** 在 Windows 的「裝置管理員 → 顯示卡」查看實際裝置、驅動提供者與版本，並在內容 → 詳細資料 → 硬體識別碼確認顯卡種類。Microsoft Basic Display Adapter 是 Windows 的通用驅動名稱，不代表硬體就是 QXL。

- 如果硬體識別碼包含 `PCI\VEN_1B36&DEV_0100&SUBSYS_11001AF4`，本功能才會考慮 QXL 驅動。
- 如果是 `PCI\VEN_1AF4&DEV_1050&SUBSYS_11001AF4&REV_01`，應使用 VirtIO GPU DOD 驅動，而不是 QXL 驅動。
- 其他顯卡（例如 GPU 直通、其他虛擬顯示裝置）不在這個自動安裝工具的範圍內。勿擅自更新其他正常運作的顯卡。

| 支援的自動安裝目標 | 官方唯讀媒體 | 驅動 |
|---|---|---|
| QXL、Windows 10 x64 用戶端（build 14393–19045） | SPICE 0.21 三檔 ISO，或 Fedora VirtIO 0.1.302-1 ISO | qxldod 10.0.0.21000 |
| VirtIO GPU、Windows 11 x64 用戶端（build 22000–26200） | Fedora VirtIO 0.1.302-1 ISO | viogpudo 100.103.104.30200 |

Windows Server、ARM、32 位元及不在上述範圍內的 Windows 版本不會自動裝驅動。已安裝且正在使用符合條件的簽署驅動時，仍可回報其正常啟用狀態，不會強制降版。不能因為 SPICE Agent 已連線就認定顯卡驅動或解析度服務正常：QEMU Guest Agent 用於本管理功能；SPICE guest agent（vdagent）與顯卡驅動、VirtIO GPU 解析度服務共同影響解析度變更。本按鈕不改變 VM 的顯卡，也不保證解決所有解析度問題。

## 一次性準備

1. 準備備用的 PVE 主控台。確認目標是 **Proxmox VE（本整合依 9.x API）、符合上表的 Windows x64 與顯卡**，且已啟用並在 Windows 執行 QEMU Guest Agent。需設定可由 Guest 讀出的 SMBIOS UUID。沒有符合的硬體，不要為了讓按鈕亮起就更換正在使用的顯示卡。
2. 準備本機信任的 PVE HTTPS 網址（主機名稱要符合憑證）。建立**非 root** 專用帳號及啟用權限分離的 API Token；在 **/vms/你的VMID** 僅授予 `VM.Audit`、`VM.Console`、`VM.GuestAgent.Unrestricted`。帳號及權限分離 Token 都必須具備這些權限。最後一項是 PVE 對 guest-exec 要求的廣泛 Guest 管理權，**不是只能裝驅動**；勿授權整個叢集。可設定 Token 到期並於用完撤銷。若管理政策不允許此權限，改用下方手動方法。
3. **兩種顯卡共用的建議光碟：** 下載指定版本的官方 [virtio-win-0.1.302.iso（0.1.302-1）](https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/archive-virtio/virtio-win-0.1.302-1/virtio-win-0.1.302.iso)。已讀取此 ISO 的目錄與對應檔案並核對下表 SHA-256。最新版本可能變動，不代表所有版本都適用；不要使用非官方來源的重新封裝檔。可由 [Fedora 官方穩定版本目錄](https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/stable-virtio/) 查詢目前版本。
4. 在 PVE 的 ISO 儲存區上傳 ISO，將它掛在**正確 VM** 的 CD/DVD 光碟機。若已有安裝光碟，請勿未經檢查就卸載或取代它。同時掛載兩份可安裝的相同驅動套件時會停止，請只留下需要使用的一份。App 不會代為上傳、掛載或更改 VM 的顯卡。

### QXL 專用的替代小型媒體

僅在支援的 Windows 10 x64 QXL VM 上，可以不用整張 VirtIO 光碟。在 Mac 從 [SPICE 官方下載頁](https://www.spice-space.org/download.html) 取得 [0.21 no-MSIs ZIP](https://www.spice-space.org/download/windows/qxl-wddm-dod/qxl-wddm-dod-0.21/spice-qxl-wddm-dod-0.21-no-MSIs.zip)。在此專案目錄執行下列指令。程式**只產生 ISO**，不會連線、掛載或安裝；若檔案不符或輸出已存在便停止。

```bash
python3 BuildSupport/prepare-qxl-media.py \
  ~/Downloads/spice-qxl-wddm-dod-0.21-no-MSIs.zip \
  ~/Downloads/QXL-0.21-win-x64.iso
```

產生後依上方步驟上傳、掛載。這個工具不是 VirtIO GPU 的媒體製作工具。

## 首次連線與安裝

1. Viewer 的「檔案 → PVE 遠端顯示修復管理連線…」。填入 PVE 位址、節點、VM ID、Token ID 及密鑰。可選擇將密鑰存入此 Mac 的鑰匙圈；預設不存。使用獨立的新 SPICE 工作階段：原來匯入的 `.vv` 不會自動取得管理權。產生新 SPICE ticket 可能使尚未使用的舊 ticket 過期。
2. 連線成功後，點工具列「安裝顯示驅動…」。先讀取 Guest 來確認 UUID、作業系統、PVE 顯卡種類與實際硬體是否一致、現有驅動與唯讀光碟的來源。**到這一步還沒有安裝。** 已裝好、找不到可信套件或條件不符便不提供安裝。
3. 核對提示中的 PVE、節點、VM ID 與所選顯示驅動。確認後才會以 Windows 原生 PnPUtil 安裝相符的 INF。顯示可能暫時中斷；**不會自動重新啟動**。不會另外安裝整套 VirtIO 工具，不會模擬按鍵、修改 Secure Boot 或停用驅動簽章。此驅動步驟不會順便安裝服務；若需要 VioGpuSrv，必須另行檢查及確認。
4. 若回報「已接受」但未確認啟用，請在裝置管理員檢查；需要重啟時自行安排；逾時、斷線或回應不明則**不會自動重送安裝**。成功的判據是實際顯示裝置狀態正常、有效簽署、使用正確的 QxlDod 或 VioGpuDod 驅動服務且版本不低於上表，而不只是安裝程式回傳 0。

## 手動安裝與解析度服務

**若不符合自動安裝條件：** 在 Windows 裝置管理員核對顯卡硬體識別碼。符合 VirtIO GPU 硬體且使用 Windows 11 x64，可將官方 0.1.302-1 ISO 掛載後，對該顯卡按「更新驅動程式 → 瀏覽我的電腦以尋找驅動程式」，指定 `D:\viogpudo\w11\amd64`（假設光碟代號為 D:，請依實際代號調整），讓 Windows 自行驗證並選擇驅動。QXL Windows 10 則選 Fedora 光碟中的 `qxldod\w10\amd64` 或小型 QXL ISO 的 `w10\amd64`；不要使用 QXL 套件更新 VirtIO 顯卡，不要強制降版或略過簽章檢查。

### VirtIO GPU：驅動已啟用但不能自動縮放

若已確認裝置為 Red Hat VirtIO GPU DOD controller，且驅動正常，但 Viewer 調整尺寸後 Guest 解析度還是不變，請檢查 **VioGpu Resolution Service**。此元件是獨立的選用功能，不是安裝顯示卡 INF 時自動註冊的功能。上游已在 [virtio-win guest tools PR #88](https://github.com/virtio-win/virtio-win-guest-tools-installer/pull/88) 加入選用安裝項目，預設不勾選。

1. 先掛載官方 0.1.302-1 唯讀光碟，從「遠端顯示修復」重新檢查。只有受管 PVE 分頁可發出安裝；一般 .vv 請改用 Windows ZIP。若服務已是 Running / Automatic，不需安裝。若已存在但停止或啟動類型不符，不會強制啟動或重設。
2. 若顯示可安裝 VioGpuSrv，確認目標 VM 並單獨同意新增服務。不進行全新安裝、整套升級、其他功能重裝或自動重開機。只接受已啟用 100.103.104.30200 驅動、原本已有同一份 0.1.302 x64 MSI 的系統層級產品、父功能已安裝且服務功能未安裝的組合。已套用的修補、轉換、未知狀態及多份光碟均停止。
   - 媒體檔案：光碟根目錄 `virtio-win-gt-x64.msi`。此 MSI **本身未簽署**，以固定 SHA-256 `4f4388468a7ac5286bd1f1924ef02e7281a60a600390a7cfcfd55809efc0889f` 核對，不是把它當成簽署過的驅動。
   - 使用 Windows Installer 維護功能：只選 `FE_viogpudo_service`，不設 `ADDLOCAL=ALL`。完成後核對原有其他功能狀態未變、服務已設為 Automatic 並正在執行。若要求重新開機或中途失聯，狀態不算成功，也不自動重送。
   - 備援 ZIP：在 Windows 系統管理員 PowerShell 執行 `.\Repair-Display.ps1` 只檢查；明確執行 `.\Repair-Display.ps1 -InstallService` 並輸入 `SERVICE` 才會安裝；與僅安裝顯卡 INF 的 `-Install` 互斥。若預檢拒絕，應先查明問題，不要關閉安全政策。
3. 可於 PowerShell 唯讀檢查服務：

   ```powershell
   Get-Service -Name VioGpuSrv | Select-Object Name, DisplayName, Status, StartType
   ```

   若服務仍未執行或安裝失敗，先查明 MSI 設定與 Windows 事件記錄，不要停用驅動簽章或以任意指令手動註冊服務。
4. 再調整 Viewer 視窗大小，分別檢查「要求的解析度」和「Guest 回報的解析度」。服務執行中也不等同於已成功套用解析度，兩者需實測。

QXL 若已正確使用 Red Hat QXL，請先查看 SPICE guest agent 的狀態與 Viewer 送出的解析度是否真的被 Guest 套用。VirtIO GPU 解析度服務不是 QXL 所必需的元件。

## 已核實的套件

### QXL 0.21

SPICE 0.21 ZIP SHA-256：`78c079c53b84cc0550841a1a8f71b6bb1fbd4caa48682cd9db132524fd9332d9`。其中 `w10/amd64` 的 INF 版本為 `10.0.0.21000`，對應硬體 ID `PCI\VEN_1B36&DEV_0100&SUBSYS_11001AF4`。Fedora 0.1.302-1 官方 ISO 的 `qxldod/w10/amd64` 三個檔案 SHA-256 完全吻合；此 ISO 的 qxldod **沒有 w11 目錄**，SPICE 0.21 的標示不是 Windows 11 相容性證明。

| 唯讀光碟檔案 | SHA-256 |
|---|---|
| qxldod.inf | `ce760456db38bc2f4169cd347ee9bd18129440da6d87274e7e3cae4814b07ab3` |
| qxldod.cat | `2d8411beb9c58ea117c34c59cecd2c0f8df0780b13120cbf6e07b966c415ba13` |
| qxldod.sys | `1b2f517044d5349c6e338c8a035274d1a423c129f376208a8702568812bcff8e` |

### VirtIO GPU 0.1.302-1

Fedora 0.1.302-1 官方 ISO 的 `viogpudo/w11/amd64`，INF 版本 `100.103.104.30200`，包含硬體 ID `PCI\VEN_1AF4&DEV_1050&SUBSYS_11001AF4&REV_01`。本功能僅選用此已核實的 Windows 11 x64 套件。INF 複製單一 viogpudo.sys，並引用 Windows 原有的 msdv.inf；此驅動步驟不會啟動 MSI；解析度服務另行確認。

| 唯讀光碟檔案 | SHA-256 |
|---|---|
| viogpudo.inf | `be012d9ed48645bb966483bf15e70cdf5eb0f84bd3bbeb1f4d4aec2d096d5c0d` |
| viogpudo.cat | `f6803e01dedd4168a8fa0e4caa11fa93b4150735c4d32f4a9369c9758e57ae20` |
| viogpudo.sys | `adb624a34dc1b6519af0601268af7c1e3e8972c16c69467f6e3144e66b67f5e1` |

上述套件的 CAT 可辨識 Microsoft Windows Hardware Compatibility Publisher 憑證；辨識憑證並不等同已在 Windows 驗證有效簽章。安裝前仍要求 Guest 確認三個 SHA-256 與 Windows 信任的有效簽章，安裝後回讀裝置。未測真實 Windows / PVE / Secure Boot 組合，不能把自動測試當成實機驗收。

管理連線只使用 PVE API、系統 HTTPS 信任及固定 guest-exec 操作。沒有通用指令、任意網址、MCP 安裝介面、外部遙測或自動升級。參考：[PVE Agent API 實作](https://github.com/proxmox/qemu-server/blob/master/src/PVE/API2/Qemu/Agent.pm)、[QEMU Guest Agent 介面](https://www.qemu.org/docs/master/interop/qemu-ga-ref.html)、[Microsoft PnPUtil 說明](https://learn.microsoft.com/en-us/windows-hardware/drivers/devtest/pnputil-command-syntax)。

0.1.302 x64 MSI 的固定 ProductCode 為 `{61CCDE52-1332-4922-8DBB-4E37FDF3FCB8}`，PackageCode 為 `{8D9321CF-DF3E-46A5-BEFC-FEBA73A477AC}`；即使版本文字相同，套件不同也不維護。
