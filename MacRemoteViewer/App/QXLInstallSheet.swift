import SwiftUI
import Security
import AppKit
import UniformTypeIdentifiers

struct QXLPanel: Identifiable {
    let id = UUID()
    let binding: QXLBinding?
    var sessionID: String? = nil
}

struct QXLBinding {
    let sessionID: String
    let generation: UUID
    let vmUUID: UUID
    let platform: DisplayRepairPlatform
    let api: QXLManagement

    @MainActor func isCurrent(in model: AppModel) -> Bool {
        guard let selected = model.session else { return false }
        return selected.sessionID == sessionID && selected.connectionGeneration == generation
        && selected.state == .connected
    }
}

enum DisplayRepairAssets {
    static func payload() throws -> LinuxRepairPayload {
        guard let script = Bundle.main.url(forResource:"install_qxl_preferred",withExtension:"py"),
              let helper = Bundle.main.url(forResource:"qxl_preferred",withExtension:"py") else {
            throw QXLError.unavailable
        }
        return try LinuxRepairPayload(installer:Data(contentsOf:script),helper:Data(contentsOf:helper))
    }

    static func archive(_ platform: DisplayRepairPlatform) -> URL? {
        let label = platform == .windows ? "Windows-x64" : "Kali-X11"
        return Bundle.main.url(forResource:"MacRemoteViewer-GuestRepair-"+label,withExtension:"zip")
    }
}
private enum QXLKeychain {
    static func query(_ target: QXLTarget) -> [String: Any] {
        [kSecClass as String:kSecClassGenericPassword, kSecAttrService as String:"com.macremoteviewer.qxl.pve.v1",
         kSecAttrAccount as String:target.account, kSecAttrSynchronizable as String:kCFBooleanFalse!]
    }
    static func load(_ t:QXLTarget) throws -> String {
        var q=query(t); q[kSecReturnData as String]=true; q[kSecMatchLimit as String]=kSecMatchLimitOne
        var item:CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary,&item)==errSecSuccess, let d=item as? Data,
              let s=String(data:d,encoding:.utf8) else { throw QXLError.denied }
        return s
    }
    static func save(_ value:String,_ t:QXLTarget) throws {
        let q=query(t), data=Data(value.utf8)
        let attrs:[String:Any]=[kSecValueData as String:data,kSecAttrAccessible as String:kSecAttrAccessibleWhenUnlockedThisDeviceOnly]
        let result=SecItemUpdate(q as CFDictionary,attrs as CFDictionary)
        if result==errSecSuccess { return }
        guard result==errSecItemNotFound, SecItemAdd(q.merging(attrs){$1} as CFDictionary,nil)==errSecSuccess else { throw QXLError.denied }
    }
    static func forget(_ t:QXLTarget) throws {
        let status=SecItemDelete(query(t) as CFDictionary)
        guard status==errSecSuccess || status==errSecItemNotFound else { throw QXLError.denied }
    }
}

struct QXLInstallSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let panel: QXLPanel
    private var binding: QXLBinding? { panel.binding }
    private var attached: SessionController? {
        guard let id = panel.sessionID ?? binding?.sessionID else { return nil }
        return model.sessions.first { $0.sessionID == id }
    }
    @State private var baseline: RemoteFrame?
    @AppStorage("qxl-origin") private var origin=""
    @AppStorage("qxl-node") private var node=""
    @AppStorage("qxl-vmid") private var vmid=""
    @AppStorage("qxl-token-id") private var tokenID=""
    @State private var secret=""
    @State private var remember=false
    @State private var busy=false
    @State private var notice=""
    @State private var permit:UUID?
    @State private var eligibleDriver:QXLResult?
    @State private var eligibleUID:Int?
    private var driverName: String? {
        if let uid = eligibleUID {
            return tr("Kali QXL helper：桌面使用者 UID \(uid)","Kali QXL helper: desktop user UID \(uid)")
        }
        switch eligibleDriver {
        case .serviceReady: return "VioGpuSrv · FE_viogpudo_service (0.1.302)"
        case .ready: return "QXL (qxldod 0.21)"
        case .virtioReady: return "VirtIO GPU (viogpudo 100.103.104.30200)"
        default: return nil
        }
    }
    @State private var task:Task<Void,Never>?
    @State private var confirm=false
    private func tr(_ zh:String,_ en:String)->String { model.settings.language == .zhHant ? zh : en }
    private var current: Bool { binding?.isCurrent(in:model) == true }
    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            Text(tr("遠端顯示修復","Remote Display Repair")).font(.headline)
            if let attached { displayStatus(attached) }
            if let b=binding {
                Text(verbatim:"\(b.api.target.origin.absoluteString)  ·  \(b.api.target.node)  ·  VM \(b.api.target.vmid)")
                if b.platform == .windows {
                    Text(tr("先查 Windows 顯卡及官方光碟；顯示驅動與選用的 VirtIO 解析度服務分開確認。", "Check Windows hardware and official media first. The display driver and optional VirtIO resolution service require separate confirmations."))
                } else {
                    Text(tr("只支援 Kali 的單一 QXL、Xfce/X11 桌面。先查 SPICE Agent 與使用者，確認後只設定下一次登入。", "Single QXL output on a Kali Xfce/X11 session only. Verify the SPICE agent and desktop user, then configure the next login."))
                }
                if permit != nil, let driver=driverName {
                    Text(verbatim:driver).font(.subheadline.weight(.semibold))
                    Button(tr("第二步：確認安裝…","Step 2: Confirm installation…")) {
                        confirm=true
                    }.disabled(!current || busy)
                } else {
                    Button(tr("第一步：檢查 Guest 與顯示","Step 1: Check guest and display")) {
                        start { await inspect(b) }
                    }.disabled(!current || busy)
                }
            } else if panel.sessionID != nil {
                Text(tr("此 .vv 分頁沒有 PVE 管理權。請使用 Guest 本機備援，或另開受管理連線；不會提升既有分頁權限。",
                        "This .vv tab has no PVE authority. Use the guest kit or open a separate managed session; the current tab is not elevated."))
                Button(tr("另開 PVE 管理連線…","Open a separate PVE managed session…")) {
                    model.qxlPanel = QXLPanel(binding:nil)
                }
            } else {
                Text(tr("先以受信任的 PVE HTTPS 位址開啟新的受管理工作階段；目前的 .vv 不會取得管理權。","Open a new managed session from a trusted PVE HTTPS origin. An imported .vv never grants management access."))
                Grid(alignment:.leading){
                    GridRow{ Text("PVE HTTPS"); TextField("https://pve.example:8006",text:$origin) }
                    GridRow{ Text(tr("節點","Node")); TextField("pve",text:$node) }
                    GridRow{ Text("VM ID"); TextField("100",text:$vmid) }
                    GridRow{ Text("Token ID"); TextField("user@pve!qxl",text:$tokenID) }
                    GridRow{ Text(tr("密鑰","Secret")); SecureField(tr("留空以使用先前儲存的密鑰","Leave blank to use saved credential"),text:$secret) }
                }
                Toggle(tr("將此 VM 的密鑰儲存在本機鑰匙圈","Save this VM credential to the local Keychain"),isOn:$remember)
                Text(tr("GuestAgent.Unrestricted 可管理整個 Guest；限單一 VM 的專用 Token，請勿使用 root。API 憑證須受 macOS 信任。","GuestAgent.Unrestricted grants broad guest access. Use a dedicated token limited to this VM, not root. macOS must trust the API certificate.")).font(.caption)
                HStack {
                    Button(tr("連線至指定 VM","Connect to this VM")) { start { await connect() } }
                    Button(tr("刪除此 VM 儲存的密鑰","Forget this VM credential")) {
                        do {try QXLKeychain.forget(target());secret="";notice=tr("已清除。","Cleared.")} catch { notice=errorText(error) }
                    }
                }.disabled(busy)
            }
            if busy { ProgressView().controlSize(.small) }
            if !notice.isEmpty { Text(verbatim:notice).textSelection(.enabled) }
            Divider()
            HStack {
                Button(tr("儲存 Windows ZIP…","Save Windows ZIP…")) { save(.windows) }
                Button(tr("儲存 Kali ZIP…","Save Kali ZIP…")) { save(.linuxQXL) }
                Link(tr("修復說明","Repair guide"),destination:URL(string:"https://github.com/jason22432150/macOS-Remote-Viewer")!)
            }.disabled(busy)
            if binding?.platform == .windows { Text(tr("缺少媒體時：掛載官方 Fedora virtio-win 0.1.302-1 ISO，或 QXL 0.21 專用驗證光碟；請勿關閉 Windows 驅動簽章。","Missing media: mount the official Fedora virtio-win 0.1.302-1 ISO or verified QXL 0.21 media. Do not disable Windows driver signing.")).font(.caption) }
            HStack {
                Link(tr("已核實光碟 0.1.302","Verified ISO 0.1.302"),destination:URL(string:"https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/archive-virtio/virtio-win-0.1.302-1/")!)
                Link("SPICE QXL",destination:URL(string:"https://www.spice-space.org/download.html")!)
                Link("VirtIO Windows",destination:URL(string:"https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/stable-virtio/")!)
                Spacer()
                Button(tr("關閉","Close")) { dismiss() }.keyboardShortcut(.cancelAction).disabled(busy)
            }
        }.padding(20).frame(width:560).interactiveDismissDisabled(busy)
        .onAppear { baseline = attached?.displaySize }
        .onDisappear { task?.cancel(); secret="" }
        .onChange(of:current) { _,value in if !value && binding != nil { permit=nil;eligibleDriver=nil;eligibleUID=nil;confirm=false;task?.cancel() } }
        .alert(tr("只修復這台 VM？","Repair only this VM?"),isPresented:$confirm) {
            Button(tr("取消","Cancel"),role:.cancel){}
            Button(tr("確認安裝","Confirm installation")) {
                guard let b=binding, let p=permit, driverName != nil, current, !busy else { return }
                permit=nil;eligibleDriver=nil;eligibleUID=nil
                start {
                    let active: @Sendable () async -> Bool = { @MainActor in b.isCurrent(in:model) }
                    do {
                        if b.platform == .windows {
                            notice = explain(try await b.api.confirm(p,stillActive:active))
                        } else {
                            let state = try await b.api.confirmLinux(p,payload:DisplayRepairAssets.payload(),stillActive:active)
                            notice = explainLinux(state)
                        }
                    } catch { notice = errorText(error) }
                }
            }
        } message:{
            if let b=binding, let driver=driverName {
                Text(verbatim:"\(b.api.target.origin.absoluteString) / \(b.api.target.node) / VM \(b.api.target.vmid)\n\(driver)\n" + (b.platform == .linuxQXL
                    ? tr("只設定這位使用者的下次 Xfce 登入，不立即改尺寸、不啟動系統服務，也不重開機。",
                         "Only set this user's next Xfce login. No immediate resize, system service or restart.")
                    : eligibleDriver == .serviceReady
                    ? tr("只為已安裝的 0.1.302 新增 VioGpuSrv，不升級、不重開機。官方 MSI 本身未簽署，以固定 SHA-256 核對；這與顯卡驅動的簽章不同。", "Add only VioGpuSrv to the installed 0.1.302 product. No upgrade or restart. The official MSI is unsigned and verified by pinned SHA-256; the display driver signature is separate.")
                    : tr("只安裝這個顯示驅動，不會自動安裝服務或重開機。顯示可能暫時中斷。確認有備用 PVE 主控台。","Only this display driver will be installed, without automatically installing a service or restarting. Display may briefly disconnect. Have a fallback PVE console available.")))
            }
        }
    }
    private func target() throws -> QXLTarget { try QXLTarget(origin:origin,node:node,vmid:vmid,tokenID:tokenID) }
    @MainActor private func start(_ op:@escaping @MainActor () async -> Void) {
        guard !busy else {return};busy=true; notice=""
        task=Task { await op();busy=false }
    }
    @MainActor private func connect() async {
        do {
            let t=try target(), value=try secret.isEmpty ? QXLKeychain.load(t) : secret
            let api=try QXLManagement(target:t,secret:value)
            let (profile,u)=try await api.openManagedSession()
            guard let platform = await api.managedPlatform() else { throw QXLError.configuration }
            try Task.checkCancellation()
            if remember { try QXLKeychain.save(value,t) }
            secret=""
            model.openQXL(profile:profile, uuid:u, platform:platform, api:api)
            dismiss()
        } catch { notice=errorText(error) }
    }
    @MainActor private func inspect(_ b:QXLBinding) async {
        permit=nil;eligibleDriver=nil;eligibleUID=nil
        if b.platform == .linuxQXL {
            do {
                let r = try await b.api.inspectLinux(expected:b.vmUUID,payload:DisplayRepairAssets.payload())
                guard current, !Task.isCancelled else { return }
                notice = explainLinux(r.state)
                permit = r.permit
                eligibleUID = r.permit != nil ? r.uid : nil
            } catch { notice = errorText(error) }
            return
        }
        do { let r=try await b.api.inspect(expected:b.vmUUID); guard current, !Task.isCancelled else{return}
            notice=explain(r.state)
            if r.state == .ready || r.state == .virtioReady || r.state == .serviceReady {
                permit=r.permit
                eligibleDriver=r.permit != nil ? r.state : nil
                if r.permit == nil {
                    notice=tr("此連線已送過安裝。請檢查裝置管理員，不會重送。","This session has submitted an installation. Check Device Manager; no retry.")
                }
            }
        } catch { notice=errorText(error) }
    }
    private func displayStatus(_ session: SessionController) -> some View {
        TimelineView(.periodic(from:.now,by:0.5)) { _ in
            let target = session.lastSentResolution
            let actual = session.displaySize
            VStack(alignment:.leading,spacing:4) {
                Text(tr("要求：","Requested: ") + size(target) + "     " + tr("Guest 回報：","Guest reported: ") + size(actual))
                Text(tr("SPICE Agent：","SPICE agent: ") + (session.agent.isConnected
                   ? (session.agent.supportsMonitorsConfig ? tr("支援顯示調整","monitor updates available") : tr("不支援顯示調整","no monitor update capability"))
                   : tr("未連線","disconnected")))
                if let stage = session.resolutionDelivery?.stage { Text(delivery(stage)) }
                if let target, let actual {
                    Text(actual == target
                        ? (baseline != nil && baseline != actual
                            ? tr("已觀察到 Guest 變更至要求的尺寸。","Guest geometry was observed changing to the request.")
                            : tr("尺寸相符，尚未證實曾變更。","Current size matches; a resize has not been verified."))
                        : tr("Guest 尚未回報要求的尺寸。","Guest has not reported the requested size."))
                }
            }.font(.caption).monospacedDigit()
        }
    }
    private func size(_ frame: RemoteFrame?) -> String { frame.map { "\($0.width)×\($0.height)" } ?? "—" }
    private func delivery(_ stage: ResolutionDeliveryStage) -> String {
        switch stage {
        case .requested: return tr("已提出要求","Requested")
        case .waitingDisplay: return tr("等待顯示通道","Waiting for display channel")
        case .queued: return tr("本機已入列，尚非 Guest 確認","Queued locally, not a guest acknowledgement")
        case .rejected: return tr("本機未派送","Local dispatch rejected")
        case .guestReportedTarget: return tr("Guest 已回報相符尺寸","Guest reported the matching size")
        }
    }
    private func save(_ platform: DisplayRepairPlatform) {
        guard let source = DisplayRepairAssets.archive(platform) else {
            notice = tr("此 App 沒有內附備援包，請使用同版 CI 產物。","This app is missing the guest kit. Use the CI artifact for this version.")
            return
        }
        let dialog = NSSavePanel()
        dialog.allowedContentTypes = [.zip]
        dialog.nameFieldStringValue = source.lastPathComponent
        dialog.begin { result in
            guard result == .OK, let destination = dialog.url else { return }
            do { try Data(contentsOf:source).write(to:destination,options:.atomic);notice=tr("已儲存備援 ZIP。","Guest kit saved.") }
            catch { notice=tr("無法儲存備援 ZIP。","Could not save the guest kit.") }
        }
    }
    private func explainLinux(_ state: LinuxRepairState) -> String {
        switch state {
        case .absent,.partial: return tr("已核對桌面使用者與 SPICE Agent，可設定一次登入啟動。","Desktop user and SPICE agent verified. Setup is available.")
        case .configured: return tr("已核對 helper 與下次登入設定，尚未驗證實際重新登入或尺寸變更。","Helper and next-login startup verified. New login and actual resize are not yet verified.")
        case .agentUnavailable: return tr("無法核對此桌面的 SPICE Agent，請使用發行版正式套件或本機備援。","Could not verify SPICE agent for this desktop. Check the distro package or use the guest kit.")
        case .unavailable: return tr("不支援的桌面、現有檔或身分；請用 Guest 本機備援。","Unverified guest identity, desktop or files. Use the local guest kit.")
        }
    }
    private func errorText(_ e:Error)->String {
        switch e as? QXLError {
        case .invalid: return tr("請檢查 HTTPS 位址、節點、VM ID 或專用 Token。","Check the HTTPS origin, node, VM ID and dedicated token.")
        case .denied: return tr("授權或鑰匙圈存取失敗。請檢查此 VM 的 Token 權限。","Access denied. Check this VM’s token and Keychain permissions.")
        case .configuration,.unsupported: return tr("身分或硬體不符。需要設定 SMBIOS UUID、相容的 x64 Windows 或 Kali QXL 顯示硬體與作用中的 QEMU Guest Agent。","Unsupported identity/device. Requires an SMBIOS UUID, supported x64 Windows or Kali QXL display hardware and QEMU Guest Agent.")
        case .uncertain: return tr("安裝結果未確認。請先在 Guest 裝置管理員查核；不會自動重送。","Installation outcome unknown. Check guest Device Manager; no automatic retry.")
        case .expired: return tr("確認已過期或使用過，請重新檢查。","Confirmation expired or consumed. Check again.")
        default: return tr("無法取得可信回應。請核對 PVE 憑證、網路、Guest Agent 及權限。","No trusted response. Check PVE TLS trust, network, guest agent and permissions.")
        }
    }
    private func virtioServiceGuidance() -> String {
        tr("不會自動啟動或重設現有服務。請在 Windows 的服務及安裝程式中確認狀態，再測試視窗大小。",
           "Existing services are not automatically started or reconfigured. Inspect Windows Services and the installed features, then test window resizing.")
    }
    private func explain(_ r:QXLResult)->String {
        switch r {
        case .serviceReady:return tr("顯示驅動正常；已核對既有產品和官方光碟，只缺選用的 VioGpuSrv 功能。","Driver active. Installed product and official media match; the optional VioGpuSrv feature is absent.")
        case .serviceInstalled:return tr("已確認只新增 VioGpuSrv，服務正在執行且設為自動。請拖曳視窗兩次，分別比對要求與 Guest 回報尺寸。","Verified: only VioGpuSrv was added; service is running and automatic. Resize twice and compare requested and guest-reported geometry.")
        case .serviceAdmin:return tr("安裝服務需要 Guest 本機系統管理員身分。未變更。","Service maintenance requires local administrator privileges. Nothing changed.")
        case .serviceUnsupported:return tr("MSI 版本、產品、修補或安裝環境不相符；不安裝或升級。","The installed product, package, patch or context does not match. No install or upgrade.")
        case .serviceInconsistent:return tr("功能與服務狀態不一致；請檢查 Windows Installer 和服務，不會重送。","Feature/service state was inconsistent. Inspect Windows Installer and Services; no automatic retry.")
        case .ready:return tr("已確認相符的 QXL 裝置與已簽署的 0.21 驅動。","Matching QXL device and signed 0.21 package verified.")
        case .virtioReady:return tr("已確認相符的 VirtIO GPU 裝置與 Windows 11 x64 簽署套件（0.1.302-1）。請確認後再安裝。","Matching VirtIO GPU device and signed Windows 11 x64 package (0.1.302-1) verified. Confirm to install.")
        case .active:return tr("已在實際 QXL 裝置上使用相符或更新的已簽署驅動。如果解析度不變，請檢查 SPICE Agent。","A matching or newer signed QXL driver is already active. Check the SPICE agent if resizing fails.")
        case .virtioActiveRunning:return tr("VirtIO GPU 已使用相容的簽署驅動，VioGpu Resolution Service 正在執行。請再測試變更視窗大小；不保證解析度已套用。","VirtIO GPU is using a compatible signed driver and VioGpu Resolution Service is running. Test window resizing; actual resolution application is not guaranteed.")
        case .virtioActiveStopped:return tr("VirtIO GPU 驅動已啟用，但 VioGpu Resolution Service 不符合「執行中且自動啟動」。","VirtIO GPU driver is active, but VioGpu Resolution Service exists but is not both running and automatic.") + "\n\n" + virtioServiceGuidance()
        case .virtioActiveMissing:return tr("VirtIO GPU 驅動已啟用，但未找到 VioGpu Resolution Service。","VirtIO GPU driver is active, but VioGpu Resolution Service was not found.") + "\n\n" + virtioServiceGuidance()
        case .virtioActiveUnknown:return tr("VirtIO GPU 驅動已啟用，但無法讀取 VioGpu Resolution Service 的狀態。請在 Windows 服務中手動確認。","VirtIO GPU driver is active, but VioGpu Resolution Service status could not be determined. Check Windows Services manually.")
        case .wrongGuest:return tr("Windows 版本、架構或 VM UUID 不相符。","Windows version, architecture or VM UUID mismatch.")
        case .noQXL:return tr("找不到唯一相容的 QXL 或 VirtIO GPU 顯示裝置。","No unique supported QXL or VirtIO GPU display device was found.")
        case .media:return tr("找不到唯一的相容唯讀驅動光碟；未安裝。","No unique compatible read-only driver CD. Nothing installed.")
        case .unsupportedPackage:return tr("此裝置或 Windows 版本沒有已核實的相容套件，不會安裝。請勿強制套用不相容的驅動。","No verified package for this device or Windows build. Nothing installed; do not force an incompatible driver.")
        case .signature:return tr("媒體內容、驗證值或 Windows 簽章不符；未安裝。","Media contents, digests or Windows signature mismatch. Nothing installed.")
        case .conflict:return tr("現有驅動狀態需人工檢查；不強制取代。","Existing driver needs manual review; no forced replacement.")
        case .staged:return tr("Windows 已接受套件，但未確認此裝置啟用。請檢查裝置管理員。","Windows accepted the package; device activation not verified. Check Device Manager.")
        case .reboot:return tr("Windows 回報需要重開機；請自行安排後再檢查。","Windows reports restart required. Restart when ready and check again.")
        case .unknown:return tr("無法確認結果，請在 Guest 檢查。","Unverified outcome. Check the guest.")
        }
    }
}
