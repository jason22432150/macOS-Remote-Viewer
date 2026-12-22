import SwiftUI
import Security

struct QXLPanel: Identifiable {
    let id = UUID()
    let binding: QXLBinding?
}

struct QXLBinding {
    let sessionID: String
    let vmUUID: UUID
    let api: QXLManagement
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
    let binding: QXLBinding?
    @AppStorage("qxl-origin") private var origin=""
    @AppStorage("qxl-node") private var node=""
    @AppStorage("qxl-vmid") private var vmid=""
    @AppStorage("qxl-token-id") private var tokenID=""
    @State private var secret=""
    @State private var remember=false
    @State private var busy=false
    @State private var notice=""
    @State private var permit:UUID?
    @State private var task:Task<Void,Never>?
    @State private var confirm=false
    private func tr(_ zh:String,_ en:String)->String { model.settings.language == .zhHant ? zh : en }
    private var current: Bool {
        guard let b=binding, let session=model.session else {return false}
        return session.sessionID==b.sessionID && session.state == .connected
    }
    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            Text(tr("Windows QXL 顯示驅動","Windows QXL display driver")).font(.headline)
            if let b=binding {
                Text(verbatim:"\(b.api.target.origin.absoluteString)  ·  \(b.api.target.node)  ·  VM \(b.api.target.vmid)")
                Text(tr("安裝前會核對 Windows、QXL 裝置與光碟上的簽章套件。只安裝顯示驅動，不會重開機。","Checks Windows, the QXL device and signed read-only media. Installs only the display driver. No restart."))
                if permit != nil {
                    Button(tr("安裝 QXL 驅動…","Install QXL driver…")) { confirm=true }.disabled(!current || busy)
                } else {
                    Button(tr("檢查安裝條件","Check installation requirements")) { start { await inspect(b) } }.disabled(!current || busy)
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
                    Button(tr("連線至指定 Windows VM","Connect to this Windows VM")) { start { await connect() } }
                    Button(tr("刪除此 VM 儲存的密鑰","Forget this VM credential")) {
                        do {try QXLKeychain.forget(target());secret="";notice=tr("已清除。","Cleared.")} catch { notice=errorText(error) }
                    }
                }.disabled(busy)
            }
            if busy { ProgressView().controlSize(.small) }
            if !notice.isEmpty { Text(verbatim:notice).textSelection(.enabled) }
            Text(tr("若缺少媒體：在 PVE 掛載含 qxldod 的官方光碟。若不相容，請在 Guest 使用官方驅動與裝置管理員，不要關閉驅動簽章。","Missing media: mount verified QXL media in PVE. For other packages use Device Manager inside the guest, without disabling driver signing.")).font(.caption)
            HStack {
                Link(tr("已核實光碟 0.1.302","Verified ISO 0.1.302"),destination:URL(string:"https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/archive-virtio/virtio-win-0.1.302-1/")!)
                Link("SPICE QXL",destination:URL(string:"https://www.spice-space.org/download.html")!)
                Link("VirtIO Windows",destination:URL(string:"https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/stable-virtio/")!)
                Spacer()
                Button(tr("關閉","Close")) { dismiss() }.keyboardShortcut(.cancelAction)
            }
        }.padding(20).frame(width:540).interactiveDismissDisabled(busy)
        .onDisappear { task?.cancel(); secret="" }
        .onChange(of:current) { _,value in if !value && binding != nil { permit=nil;confirm=false;task?.cancel() } }
        .task { if let b=binding, current { busy=true; await inspect(b); busy=false } }
        .alert(tr("安裝到此 Windows VM？","Install on this Windows VM?"),isPresented:$confirm) {
            Button(tr("取消","Cancel"),role:.cancel){}
            Button(tr("確認安裝","Confirm installation")) {
                guard let b=binding, let p=permit, current else { return }
                permit=nil
                start {
                    do {let result=try await b.api.confirm(p,stillActive:{ @MainActor in
                        model.session?.sessionID == b.sessionID && model.session?.state == .connected
                    });notice=explain(result)} catch {notice=errorText(error)}
                }
            }
        } message:{
            if let b=binding { Text(verbatim:"\(b.api.target.origin.absoluteString) / \(b.api.target.node) / VM \(b.api.target.vmid)\n" + tr("顯示可能暫時中斷。確認有備用 PVE 主控台。","Display may briefly disconnect. Have a fallback PVE console available.")) }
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
            try Task.checkCancellation()
            if remember { try QXLKeychain.save(value,t) }
            secret=""
            model.openQXL(profile:profile, uuid:u, api:api)
            dismiss()
        } catch { notice=errorText(error) }
    }
    @MainActor private func inspect(_ b:QXLBinding) async {
        permit=nil
        do { let r=try await b.api.inspect(expected:b.vmUUID); guard current, !Task.isCancelled else{return}
            permit=r.permit;notice=explain(r.state)
            if r.state == .ready && r.permit == nil { notice=tr("此連線已送過安裝。請檢查裝置管理員，不會重送。","This session has submitted an installation. Check Device Manager; no retry.") }
        } catch { notice=errorText(error) }
    }
    private func errorText(_ e:Error)->String {
        switch e as? QXLError {
        case .invalid: return tr("請檢查 HTTPS 位址、節點、VM ID 或專用 Token。","Check the HTTPS origin, node, VM ID and dedicated token.")
        case .denied: return tr("授權或鑰匙圈存取失敗。請檢查此 VM 的 Token 權限。","Access denied. Check this VM’s token and Keychain permissions.")
        case .configuration,.unsupported: return tr("身分或硬體不符。需要設定 SMBIOS UUID、QXL 的 x64 Windows VM 與作用中的 QEMU Guest Agent。","Unsupported identity/device. Requires an SMBIOS UUID, QXL, x64 Windows and QEMU Guest Agent.")
        case .uncertain: return tr("安裝結果未確認。請先在 Guest 裝置管理員查核；不會自動重送。","Installation outcome unknown. Check guest Device Manager; no automatic retry.")
        case .expired: return tr("確認已過期或使用過，請重新檢查。","Confirmation expired or consumed. Check again.")
        default: return tr("無法取得可信回應。請核對 PVE 憑證、網路、Guest Agent 及權限。","No trusted response. Check PVE TLS trust, network, guest agent and permissions.")
        }
    }
    private func explain(_ r:QXLResult)->String {
        switch r {
        case .ready:return tr("已確認相符的 QXL 裝置與已簽署的 0.21 驅動。","Matching QXL device and signed 0.21 package verified.")
        case .active:return tr("已在實際 QXL 裝置上使用相符或更新的已簽署驅動。如果解析度不變，請檢查 SPICE Agent。","A matching or newer signed QXL driver is already active. Check the SPICE agent if resizing fails.")
        case .wrongGuest:return tr("Windows 版本、架構或 VM UUID 不相符。","Windows version, architecture or VM UUID mismatch.")
        case .noQXL:return tr("找不到唯一符合此 INF 的 QXL 顯示裝置。","No unique QXL device matches this INF.")
        case .media:return tr("找不到唯一的相容唯讀驅動光碟；未安裝。","No unique compatible read-only driver CD. Nothing installed.")
        case .unsupportedPackage:return tr("此 Windows 版本沒有已核實的相容套件，不會安裝。請勿在 Windows 11 強制套用 w10 驅動。","No verified package for this Windows build. Nothing installed; do not force the w10 driver onto Windows 11.")
        case .signature:return tr("媒體內容、驗證值或 Windows 簽章不符；未安裝。","Media contents, digests or Windows signature mismatch. Nothing installed.")
        case .conflict:return tr("現有驅動狀態需人工檢查；不強制取代。","Existing driver needs manual review; no forced replacement.")
        case .staged:return tr("Windows 已接受套件，但未確認此裝置啟用。請檢查裝置管理員。","Windows accepted the package; device activation not verified. Check Device Manager.")
        case .reboot:return tr("Windows 回報需要重開機；請自行安排後再檢查。","Windows reports restart required. Restart when ready and check again.")
        case .unknown:return tr("無法確認結果，請在 Guest 檢查。","Unverified outcome. Check the guest.")
        }
    }
}
