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
    let panel: QXLPanel
    let utility: RepairUtility
    private var job: RepairJob { utility.job }
    private var busy: Bool { job.phase != nil }
    private var notice: String {
        get { job.notice }
        nonmutating set { job.notice = newValue }
    }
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
    private var secret: String {
        get { job.secret }
        nonmutating set { job.secret = newValue }
    }
    @State private var remember=false
    private var permit: UUID? {
        get { job.permit }
        nonmutating set { job.permit = newValue }
    }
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
    @State private var showManual=false
    private func tr(_ zh:String,_ en:String)->String { model.settings.language == .zhHant ? zh : en }
    private var current: Bool { binding?.isCurrent(in:model) == true }
    var body: some View {
        Group {
            if showManual {
                DisplayRepairManual(zh: model.settings.language == .zhHant,
                    initialKali: binding?.platform == .linuxQXL, save: save,
                    done: { showManual = false })
            } else {
                ScrollView { controls.padding(16).frame(maxWidth: .infinity, alignment: .leading) }
            }
        }
        .onAppear { if baseline == nil { baseline = attached?.displaySize } }
        .onChange(of: current) { _, value in
            if !value && binding != nil {
                permit = nil; eligibleDriver = nil; eligibleUID = nil
                job.invalidateAuthority()
            }
        }
    }
    private var controls: some View {
        VStack(alignment:.leading,spacing:12) {
            Label(tr("遠端顯示修復","Remote Display Repair"), systemImage: "wrench.and.screwdriver").font(.headline)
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
                    if job.confirming {
                        installationConfirmation
                    } else {
                        Button(tr("第二步：確認安裝…","Step 2: Confirm installation…")) {
                            job.confirming = true
                        }.disabled(!current || busy)
                    }
                } else {
                    Button(tr("第一步：檢查 Guest 與顯示","Step 1: Check guest and display")) {
                        job.start(.checking) { await inspect(b) }
                    }.disabled(!current || busy)
                }
            } else if panel.sessionID != nil {
                Text(tr("此 .vv 分頁沒有 PVE 管理權。請使用 Guest 本機備援，或另開受管理連線；不會提升既有分頁權限。",
                        "This .vv tab has no PVE authority. Use the guest kit or open a separate managed session; the current tab is not elevated."))
                Button(tr("另開 PVE 管理連線…","Open a separate PVE managed session…")) {
                    model.showRepair()
                }
            } else {
                Text(tr("先以受信任的 PVE HTTPS 位址開啟新的受管理工作階段；目前的 .vv 不會取得管理權。","Open a new managed session from a trusted PVE HTTPS origin. An imported .vv never grants management access."))
                Grid(alignment:.leading){
                    GridRow{ Text("PVE HTTPS"); TextField("https://pve.example:8006",text:$origin) }
                    GridRow{ Text(tr("節點","Node")); TextField("pve",text:$node) }
                    GridRow{ Text("VM ID"); TextField("100",text:$vmid) }
                    GridRow{ Text("Token ID"); TextField("user@pve!qxl",text:$tokenID) }
                    GridRow{ Text(tr("密鑰","Secret")); SecureField(tr("留空以使用先前儲存的密鑰","Leave blank to use saved credential"),text: Binding(get: { job.secret }, set: { job.secret = $0 })) }
                }
                .disabled(busy)
                Toggle(tr("將此 VM 的密鑰儲存在本機鑰匙圈","Save this VM credential to the local Keychain"),isOn:$remember).disabled(busy)
                Text(tr("GuestAgent.Unrestricted 可管理整個 Guest；限單一 VM 的專用 Token，請勿使用 root。API 憑證須受 macOS 信任。","GuestAgent.Unrestricted grants broad guest access. Use a dedicated token limited to this VM, not root. macOS must trust the API certificate.")).font(.caption)
                HStack {
                    Button(tr("連線至指定 VM","Connect to this VM")) { beginConnection() }
                    Button(tr("刪除此 VM 儲存的密鑰","Forget this VM credential")) {
                        do {try QXLKeychain.forget(target());secret="";notice=tr("已清除。","Cleared.")} catch { notice=errorText(error) }
                    }
                }.disabled(busy)
            }
            if let phase = job.phase {
                HStack {
                    ProgressView().controlSize(.small)
                    switch phase {
                    case .connecting: Text(tr("正在建立管理連線…","Opening managed connection…"))
                    case .checking: Text(tr("正在檢查 Guest…","Checking guest…"))
                    case .installing: Text(tr("已確認，等待 Guest 回報…","Confirmed; awaiting guest result…"))
                    }
                }.accessibilityElement(children: .combine)
            }
            if !notice.isEmpty { Text(verbatim:notice).textSelection(.enabled) }
            Divider()
            Button(tr("手動安裝教學…","Manual install guide…")) { showManual = true }
            DisclosureGroup(tr("備援安裝包及下載網址","Guest kits and download links")) {
                VStack(alignment:.leading,spacing:7) {
                    Button(tr("儲存 Windows ZIP…","Save Windows ZIP…")) { save(.windows) }
                    Button(tr("儲存 Kali ZIP…","Save Kali ZIP…")) { save(.linuxQXL) }
                    if binding?.platform == .windows {
                        Text(tr("缺少媒體時：掛載官方 Fedora virtio-win 0.1.302-1 ISO，或 QXL 0.21 專用驗證光碟；請勿關閉 Windows 驅動簽章。","Missing media: mount the official Fedora virtio-win 0.1.302-1 ISO or verified QXL 0.21 media. Do not disable Windows driver signing.")).font(.caption)
                    }
                    Link(tr("已核實光碟 0.1.302","Verified ISO 0.1.302"),destination:URL(string:"https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/archive-virtio/virtio-win-0.1.302-1/")!)
                    Link("SPICE QXL",destination:URL(string:"https://www.spice-space.org/download.html")!)
                    Link("VirtIO Windows",destination:URL(string:"https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/stable-virtio/")!)
                }.frame(maxWidth:.infinity,alignment:.leading).padding(.top,5)
            }
            Divider()
            HStack {
                Text(tr("隱藏視窗不會停止已開始的操作。","Hiding this window does not stop work in progress.")).font(.caption)
                Spacer()
                Button(tr("隱藏","Hide")) { utility.hide() }
            }
        }
    }
    private var installationConfirmation: some View {
        VStack(alignment:.leading,spacing:8) {
            Text(tr("只修復這台 VM？","Repair only this VM?")).font(.headline)
            if let b=binding, let driver=driverName {
                Text(verbatim:"\(b.api.target.origin.absoluteString) / \(b.api.target.node) / VM \(b.api.target.vmid)\n\(driver)\n" + (b.platform == .linuxQXL
                    ? tr("只設定這位使用者的下次 Xfce 登入，不立即改尺寸、不啟動系統服務，也不重開機。",
                         "Only set this user's next Xfce login. No immediate resize, system service or restart.")
                    : eligibleDriver == .serviceReady
                    ? tr("只為已安裝的 0.1.302 新增 VioGpuSrv，不升級、不重開機。官方 MSI 本身未簽署，以固定 SHA-256 核對；這與顯卡驅動的簽章不同。", "Add only VioGpuSrv to the installed 0.1.302 product. No upgrade or restart. The official MSI is unsigned and verified by pinned SHA-256; the display driver signature is separate.")
                    : tr("只安裝這個顯示驅動，不會自動安裝服務或重開機。顯示可能暫時中斷。確認有備用 PVE 主控台。","Only this display driver will be installed, without automatically installing a service or restarting. Display may briefly disconnect. Have a fallback PVE console available.")))
            }
            HStack {
                Button(tr("取消","Cancel")) { job.confirming = false }
                Button(tr("確認安裝","Confirm installation")) {
                    guard let b=binding, let p=permit, driverName != nil, current, !busy else { return }
                    permit=nil;eligibleDriver=nil;eligibleUID=nil
                    job.confirming = false
                    let epoch = job.authorityEpoch
                    job.start(.installing) {
                        let active: @Sendable () async -> Bool = { @MainActor in
                            job.authorityEpoch == epoch && b.isCurrent(in:model)
                        }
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
            }.disabled(!current || busy)
        }.padding(10).background(.quaternary,in:RoundedRectangle(cornerRadius:8))
    }
    private func target() throws -> QXLTarget { try QXLTarget(origin:origin,node:node,vmid:vmid,tokenID:tokenID) }
    @MainActor private func beginConnection() {
        guard !busy else { return }
        do {
            let destination = try target()
            let enteredSecret = secret
            let saveCredential = remember
            let selectedAtStart = model.selectedSessionID
            job.start(.connecting) {
                do {
                    let value = try enteredSecret.isEmpty ? QXLKeychain.load(destination) : enteredSecret
                    let api = try QXLManagement(target: destination, secret: value)
                    let (profile, uuid) = try await api.openManagedSession()
                    guard let platform = await api.managedPlatform() else { throw QXLError.configuration }
                    try Task.checkCancellation()
                    if saveCredential { try QXLKeychain.save(value, destination) }
                    secret = ""
                    let select = utility.window.isVisible && !utility.window.isMiniaturized
                        && selectedAtStart == model.selectedSessionID
                        && utility.window.isKeyWindow
                    model.openQXL(profile: profile, uuid: uuid, platform: platform, api: api, selectNewTab: select)
                    utility.hide()
                } catch { notice = errorText(error) }
            }
        } catch { notice = errorText(error) }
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
                Text(verbatim: session.profile?.title ?? "SPICE").font(.subheadline.bold())
                Text(tr("連線：","Connection: ") + connectionLabel(session.state))
                LabeledContent(tr("Guest 目前解析度","Guest resolution"), value: size(actual))
                LabeledContent(tr("要求的解析度","Requested resolution"), value: size(target))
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
    private func connectionLabel(_ state: SessionState) -> String {
        switch state {
        case .connected: return tr("已連線", "Connected")
        case .connecting, .parsing: return tr("連線中", "Connecting")
        case .disconnecting: return tr("中斷連線中", "Disconnecting")
        case .failed: return tr("連線失敗", "Connection failed")
        case .disconnected: return tr("已中斷", "Disconnected")
        case .idle: return tr("待命", "Idle")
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
        dialog.beginSheetModal(for: utility.window) { result in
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


/// Offline instructions only. No guest, management binding, credentials or installer capability.
private struct DisplayRepairManual: View {
    let zh: Bool
    let save: (DisplayRepairPlatform) -> Void
    let done: () -> Void
    @State private var kali: Bool
    @State private var copied: String?
    init(zh: Bool, initialKali: Bool, save: @escaping (DisplayRepairPlatform) -> Void, done: @escaping () -> Void) {
        self.zh = zh; self.save = save; self.done = done; _kali = State(initialValue: initialKali)
    }
    private func t(_ a:String,_ b:String) -> String { zh ? a : b }
    private let repo = "https://github.com/jason22432150/macOS-Remote-Viewer"
    private let docs = "https://github.com/jason22432150/macOS-Remote-Viewer/blob/c8535c86ecacdcecf95c4c4fa89afb2c0b2d8924/docs/"
    private let pin = "4f4388468a7ac5286bd1f1924ef02e7281a60a600390a7cfcfd55809efc0889f"
    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            Text(t("手動安裝：遠端顯示修復","Manual installation: remote display repair")).font(.title2.bold())
            Text(t("先保留備用的 PVE 主控台。下列指令在遠端 Guest 執行，不是在 Mac 或 PVE 主機。教學不會執行指令。","Keep a fallback PVE console open. Run the commands inside the guest, not on the Mac or PVE host. This guide never runs them for you."))
            Picker(t("客體系統","Guest OS"),selection:$kali) {
                Text("Windows").tag(false); Text("Kali Linux").tag(true)
            }.pickerStyle(.segmented)
            Divider()
            ScrollView {
                VStack(alignment:.leading,spacing:9) {
                    if kali { linuxSteps } else { windowsSteps }
                    heading(t("最後：驗證實際畫面","Finally: verify the actual display"))
                    para("先選兩個 Guest 支援的尺寸，逐次改 Viewer 視窗，比對「要求」與「Guest 回報」。兩次都跟隨才算成功。如果只在 Retina 模式失敗，先關閉原生像素重測。若 SPICE Agent 未連線，先檢查 Guest 裡的 SPICE Agent，不要反覆裝驅動。","Choose two guest-supported sizes. Resize once to each and compare Requested with Guest reported. Both must follow. If only Retina fails, switch off native pixels and retest. If the SPICE agent is disconnected, check it in the guest instead of reinstalling drivers.")
                    para("實機手動測試曾讓 Windows 在 1512×856 與 1010×526 間切換，Kali 則在 1280×800 與 1280×720 間切換。這不是所有尺寸或一鍵安裝的實機保證。","Manual guest tests observed Windows switch between 1512×856 and 1010×526, and Kali between 1280×800 and 1280×720. This does not validate every size or the one-click installer on your VM.")
                    web(t("對照專案技術說明","Read the project’s technical notes"),docs + (kali ? "linux-qxl-resize.md" : "windows-qxl-driver.md"))
                }.frame(maxWidth:.infinity,alignment:.leading).padding(.trailing,8)
            }.id(kali)
            Divider()
            HStack {
                Button(kali ? t("儲存 Kali 備援 ZIP…","Save Kali kit…") : t("儲存 Windows 備援 ZIP…","Save Windows kit…")) { save(kali ? .linuxQXL : .windows) }
                Spacer()
                Button(t("完成","Done")) { done() }
            }
        }.padding(20).frame(maxWidth:.infinity,maxHeight:.infinity)
    }
    private func heading(_ title:String) -> some View { Text(verbatim:title).font(.headline).padding(.top,6) }
    private func para(_ a:String,_ b:String) -> some View { Text(verbatim:t(a,b)).textSelection(.enabled).fixedSize(horizontal:false,vertical:true) }
    private func copy(_ value:String) -> some View {
        Button(copied == value ? t("已複製","Copied") : t("複製","Copy")) {
            let board = NSPasteboard.general; board.clearContents()
            if board.setString(value,forType:.string) { copied = value }
        }.controlSize(.small).accessibilityLabel(t("複製：","Copy: ") + value)
    }
    private func command(_ value:String) -> some View {
        HStack(alignment:.top) {
            Text(verbatim:value).font(.system(.callout,design:.monospaced)).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
            Spacer(minLength:6); copy(value)
        }.padding(8).background(.quaternary,in:RoundedRectangle(cornerRadius:6))
    }
    private func web(_ label:String,_ address:String) -> some View {
        VStack(alignment:.leading,spacing:2) {
            if let url = URL(string:address) { Link(label,destination:url) }
            HStack(alignment:.top) {
                Text(verbatim:address).font(.caption).foregroundStyle(.secondary).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                Spacer(minLength:6); copy(address)
            }
        }
    }
    @ViewBuilder private var kit: some View {
        para("按下方「儲存備援 ZIP」取得此版內附工具，傳到 Guest 後解壓。也可從相同 commit 的成功 CI → Artifacts → MacRemoteViewer-GuestRepair-kits 下載。用附帶的 .sha256 比對內層 ZIP，並核對 manifest.json 的 sourceCommit。","Save the bundled kit below, transfer it to the guest and unzip it. Alternatively, open a successful CI run for the same commit and download Artifacts → MacRemoteViewer-GuestRepair-kits. Compare the inner ZIP against its .sha256 and verify sourceCommit in manifest.json.")
        web(t("各版本 CI 下載頁","CI downloads by version"),repo + "/actions/workflows/ci.yml")
    }
    @ViewBuilder private var windowsSteps: some View {
        Group {
            heading(t("1　辨識顯示卡","1　Identify the display adapter"))
        para("裝置管理員 → 顯示卡 → 內容 → 詳細資料 → 硬體識別碼。顯示「Microsoft 基本顯示卡」不足以辨識晶片。只有以下配對適用；若是 ARM、Server、其他顯卡或版本不符，請停止。","Device Manager → Display adapters → Properties → Details → Hardware Ids. “Microsoft Basic Display Adapter” alone does not identify the device. Use only the following pairs. Stop for ARM, Server, other GPUs or unsupported builds.")
        command(#"Windows 10 x64 (14393–19045): PCI\VEN_1B36&DEV_0100&SUBSYS_11001AF4"#)
        command(#"Windows 11 x64 (22000–26200): PCI\VEN_1AF4&DEV_1050&SUBSYS_11001AF4&REV_01"#)
        }
        Group {
            heading(t("2　下載並掛載官方媒體","2　Download and mount official media"))
        web(t("下載：已核對的 Fedora 0.1.302-1 ISO","Download: verified Fedora 0.1.302-1 ISO"),"https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/archive-virtio/virtio-win-0.1.302-1/virtio-win-0.1.302.iso")
        web(t("Fedora 穩定版本目錄（新版不等於已驗證）","Fedora stable directory (newer versions are not verified here)"),"https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/stable-virtio/")
        web(t("SPICE 官方下載頁","SPICE official downloads"),"https://www.spice-space.org/download.html")
        web(t("替代下載：僅 Windows 10 QXL 0.21 ZIP","Alternative: Windows 10 QXL 0.21 ZIP only"),"https://www.spice-space.org/download/windows/qxl-wddm-dod/qxl-wddm-dod-0.21/spice-qxl-wddm-dod-0.21-no-MSIs.zip")
        para("將 ISO 上傳 PVE 的 ISO 儲存區 → 指定 VM → Hardware → CD/DVD Drive → 選該 ISO。先查現有光碟用途，不要直接取代；確認 Windows 的光碟代號（以下假設 D:）。QXL 替代 ZIP 可傳到 Windows 解壓，不是 VirtIO GPU 套件。","Upload the ISO to PVE ISO storage → target VM → Hardware → CD/DVD Drive → select the ISO. Don’t replace media still in use. Confirm the guest drive letter (D: below). The alternative QXL ZIP can be extracted in Windows; it is not a VirtIO GPU driver.")
        }
        Group {
            heading(t("3　裝置管理員安裝顯示驅動","3　Install the display driver in Device Manager"))
        para("只對相符顯卡按「更新驅動程式 → 瀏覽我的電腦以尋找驅動程式」，選下列對應資料夾。讓 Windows 驗證簽章並選擇驅動。安裝後到內容確認裝置正常，Win10 為 QXL DOD，Win11 為 VirtIO GPU DOD；已有正常驅動不必重裝。","On the matched adapter choose Update driver → Browse my computer for drivers and select the matching folder below. Let Windows validate and select the signed driver. Check Properties for a working QXL DOD (Win10) or VirtIO GPU DOD (Win11); do not reinstall a working driver.")
        command(#"QXL: D:\qxldod\w10\amd64\qxldod.inf"#)
        command(#"VirtIO GPU: D:\viogpudo\w11\amd64\viogpudo.inf"#)
        para("若用 QXL 小型 ZIP，選解壓後的 w10\\amd64。不要強制降級、停用 Secure Boot 或驅動簽章。若 Windows 要求重新開機，自行安排。","With the small QXL ZIP, select its extracted w10\\amd64. Do not force a downgrade or disable Secure Boot or signature checks. Schedule any restart Windows requests yourself.")
        }
        Group {
            heading(t("4　僅 Win11 VirtIO：驅動正常但視窗不跟隨","4　Win11 VirtIO only: driver works but resizing does not"))
        command("Get-Service -Name VioGpuSrv | Select-Object Name, Status, StartType")
        para("Running / Automatic 就跳到驗證；服務已存在卻停止或被停用時，先查 Windows 服務與事件檢視器，不要覆寫。找不到服務時，以下只適用於已裝 0.1.302 x64 驅動套件、Viogpudo 功能與 100.103.104.30200 驅動的 Guest。不是同版維護就取消，不要改裝整套。","If Running / Automatic, proceed to verification. If the service already exists but is stopped or disabled, inspect Services and Event Viewer first. If missing, proceed only on the existing 0.1.302 x64 installer product with Viogpudo and active driver 100.103.104.30200. Cancel a fresh install or upgrade.")
        command(#"(Get-FileHash 'D:\virtio-win-gt-x64.msi' -Algorithm SHA256).Hash"#)
        command(pin)
        para("上方 MSI 本身未簽署，與已簽署的顯卡驅動不同。只在官方唯讀光碟的 SHA-256 完全相符時開啟該 MSI：Change／Modify → Viogpudo → VioGpu Resolution Service → 安裝到本機。保留其他功能選項不變。若無修改選項或校驗不符即取消。完成後再查服務。","The MSI itself is unsigned, unlike the signed GPU driver. Open the MSI from official read-only media only if its SHA-256 matches exactly. Choose Change/Modify → Viogpudo → VioGpu Resolution Service → install locally. Leave all other features unchanged. Cancel if maintenance is unavailable or the hash differs. Recheck the service.")
        }
        Group {
            heading(t("另一條路：Guest 備援工具","Alternative: guest-local kit"))
        kit
        command("Get-FileHash .\\MacRemoteViewer-GuestRepair-Windows-x64.zip -Algorithm SHA256")
        para("在 Guest 解壓目錄的系統管理員 PowerShell 先執行唯讀檢查，再單獨選一項。驅動輸入 INSTALL；服務輸入 SERVICE。不會自動重開。若執行原則阻擋，改用上面的官方 GUI 步驟，不要略過原則。","From the extracted directory in an administrator PowerShell, check first, then choose only one operation. Confirm the driver with INSTALL or the service with SERVICE. No automatic reboot. If execution policy blocks the kit, use the official GUI steps; do not bypass policy.")
        command(#".\Repair-Display.ps1"#); command(#".\Repair-Display.ps1 -Install"#); command(#".\Repair-Display.ps1 -InstallService"#)
        }
    }
    @ViewBuilder private var linuxSteps: some View {
        Group {
            heading(t("1　從 Kali 的本機桌面確認環境","1　Check the local Kali desktop"))
        para("只適用於單一 QXL 輸出的 Kali Xfce/X11。請在登入桌面的終端機執行，不要用 SSH、sudo 或 Wayland。需要 Python 3.8+、/usr/bin/xrandr（x11-xserver-utils）與運作中的 SPICE 桌面 Agent。","Only for Kali Xfce/X11 with one active QXL output. Use the logged-in desktop terminal, not SSH, sudo or Wayland. Requires Python 3.8+, /usr/bin/xrandr (x11-xserver-utils), and a working SPICE desktop agent.")
        command(#"printf '%s\n' "$XDG_SESSION_TYPE"; xrandr --query"#)
        }
        Group {
            heading(t("2　先試一次，不安裝","2　Try one resize without installing"))
        para("確認為 x11，記下唯一連線輸出名稱與標 * 的原尺寸。改 Viewer 視窗，再查一次；只有 + 首選尺寸等於要求值但 * 沒變，才套用。Virtual-1 是範例，換成實際輸出。要還原，在桌面「顯示」選回記下的原模式與更新率。","Confirm x11. Note the single connected output and its original * mode and refresh. Resize the Viewer, then query again. Apply only if + (preferred) matches your request but * (active) has not changed. Replace Virtual-1 with the actual output. To undo, select the original mode and refresh in desktop Display settings.")
        command("xrandr --output Virtual-1 --preferred")
        }
        Group {
            heading(t("3　需要下次登入自動跟隨時","3　Enable following on next login"))
        kit
        command("sha256sum -c MacRemoteViewer-GuestRepair-Kali-X11.zip.sha256")
        para("解壓到 Guest 並切換到該目錄。用已登入桌面的使用者先檢查；符合條件再安裝。只設定下次登入，不會立刻變更解析度。","Extract in the guest and open a terminal in that directory. As the logged-in desktop user, check before installing. Installation sets up the next login; it does not resize immediately.")
        command("python3 install_qxl_preferred.py --check")
        command("python3 install_qxl_preferred.py --install --yes")
        }
        Group {
            heading(t("4　立即測試或移除","4　Test now or uninstall"))
        para("尚未登出且沒有其他 watcher 時，可手動啟動下列程式，再改視窗大小。不要與自訂 watcher 或登入啟動的版本並行。前景程式按 Ctrl+C 停止；已自動啟動則先結束該 watcher。移除前先停止，移除不會還原目前尺寸。","Before logging out, start the following only if no watcher is already running, then resize the window. Never run beside another watcher or the autostart instance. Ctrl+C stops a foreground watcher; stop an autostart instance before uninstalling. Removing the helper does not revert the current mode.")
        command("~/.local/libexec/mrv-qxl-display-repair/watch")
        command("python3 install_qxl_preferred.py --uninstall --yes")
        }
    }
}
