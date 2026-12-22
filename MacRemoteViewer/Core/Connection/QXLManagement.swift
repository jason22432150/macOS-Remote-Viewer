import Foundation

private final class RejectQXLRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}

struct QXLPreflight: Sendable {
    let state: QXLResult
    let permit: UUID?
}

actor QXLManagement {
    nonisolated let target: QXLTarget
    private let secret: ConnectionProfile.Ticket
    private let send: @Sendable (URLRequest) async throws -> Data
    private struct Hardware: Equatable, Sendable {
        let uuid: UUID
        let adapter: QXLAdapter
        let display: String
        let platform: DisplayRepairPlatform
    }
    private enum Action { case driver, service }
    private var attemptedService = false
    private var boundHardware: Hardware?
    private var permit: (id: UUID, subject: Hardware, action: Action, until: ContinuousClock.Instant)?
    private var linuxPermit: (id: UUID, subject: Hardware, desktop: String, uid: Int, until: ContinuousClock.Instant)?
    private var busy = false
    private var attemptedInstall = false

    init(target: QXLTarget, secret: String, send: @escaping @Sendable (URLRequest) async throws -> Data = QXLManagement.network) throws {
        guard (1...200).contains(secret.utf8.count), secret.utf8.allSatisfy({ (33...126).contains($0) }) else { throw QXLError.invalid }
        self.target = target; self.secret = .init(secret); self.send = send
    }
    static func network(_ request: URLRequest) async throws -> Data {
        let c = URLSessionConfiguration.ephemeral
        c.httpCookieStorage = nil; c.httpShouldSetCookies = false; c.urlCredentialStorage = nil
        c.urlCache = nil; c.requestCachePolicy = .reloadIgnoringLocalCacheData
        c.timeoutIntervalForRequest = 12; c.timeoutIntervalForResource = 20
        let session = URLSession(configuration: c, delegate: RejectQXLRedirect(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        let (bytes,response) = try await session.bytes(for: request)
        guard let h = response as? HTTPURLResponse, h.url == request.url else { throw QXLError.unavailable }
        if h.statusCode == 401 || h.statusCode == 403 { throw QXLError.denied }
        guard h.statusCode == 200, h.expectedContentLength <= 131072 else { throw QXLError.unavailable }
        var d = Data()
        for try await byte in bytes {
            guard d.count < 131072 else { throw QXLError.unavailable }
            d.append(byte)
        }
        return d
    }

    // No API path, executable or request body is exposed to UI, preferences, URLs or MCP.
    private func call(_ suffix: String, query: [URLQueryItem] = [], post: [String:Any]? = nil) async throws -> [String:Any] {
        var url = URLComponents(url: target.origin, resolvingAgainstBaseURL: false)!
        url.path = "/api2/json/nodes/\(target.node)/qemu/\(target.vmid)/" + suffix
        url.queryItems = query.isEmpty ? nil : query
        guard let endpoint = url.url else { throw QXLError.invalid }
        var req = URLRequest(url:endpoint)
        req.setValue("PVEAPIToken=\(target.tokenID)=\(secret.value)", forHTTPHeaderField:"Authorization")
        req.setValue("application/json", forHTTPHeaderField:"Accept")
        if let post {
            req.httpMethod = "POST"; req.setValue("application/json", forHTTPHeaderField:"Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject:post)
        }
        let data = try await send(req)
        guard data.count <= 131072,
              let envelope = try JSONSerialization.jsonObject(with:data) as? [String:Any],
              let result = envelope["data"] as? [String:Any] else { throw QXLError.unavailable }
        return result
    }

    private func identity() async throws -> Hardware {
        let config = try await call("config", query:[.init(name:"current",value:"1")])
        guard let raw=config["vga"] as? String, let s=config["smbios1"] as? String else { throw QXLError.configuration }
        let types=raw.split(separator:",").compactMap { field -> String? in
            if field.hasPrefix("type=") {return String(field.dropFirst(5))}
            return field.contains("=") ? nil : String(field)
        }
        guard types.count == 1 else {throw QXLError.configuration}
        let adapter: QXLAdapter
        switch types[0] {
        case "qxl","qxl2","qxl3","qxl4": adapter = .qxl
        case "virtio": adapter = .virtio
        default: throw QXLError.unsupported
        }
        let uuidFields = s.split(separator:",").filter{$0.hasPrefix("uuid=")}
        guard uuidFields.count == 1, let u = UUID(uuidString:String(uuidFields[0].dropFirst(5))),
              !["00000000-0000-0000-0000-000000000000","FFFFFFFF-FFFF-FFFF-FFFF-FFFFFFFFFFFF"].contains(u.uuidString) else { throw QXLError.configuration }
        let os = try await call("agent/get-osinfo")
        guard let result = os["result"] as? [String:Any], let osID = result["id"] as? String,
              ["x86_64","amd64"].contains((result["machine"] as? String)?.lowercased() ?? "") else { throw QXLError.unsupported }
        switch osID {
        case "mswindows":
            return Hardware(uuid:u,adapter:adapter,display:raw,platform:.windows)
        case "kali" where types[0] == "qxl":
            return Hardware(uuid:u,adapter:.qxl,display:raw,platform:.linuxQXL)
        default: throw QXLError.unsupported
        }
    }

    /// Imported .vv files do not create a management binding. Generate and validate a fresh
    /// profile from the authenticated /nodes/N/qemu/ID/spiceproxy endpoint, in memory only.
    func openManagedSession() async throws -> (ConnectionProfile, UUID) {
        let hardware = try await identity()
        let response = try await call("spiceproxy", post:["proxy":target.origin.host!.trimmingCharacters(in:CharacterSet(charactersIn:"[]"))])
        let portText = response["tls-port"].map{String(describing:$0)} ?? ""
        guard response["type"] as? String == "spice", let port = UInt16(portText),
              let host = response["host"] as? String, let pw = response["password"] as? String,
              let ca = response["ca"] as? String, let subject = response["host-subject"] as? String,
              let proxyString = response["proxy"] as? String, let proxy = URL(string:proxyString),
              proxy.host?.lowercased() == target.origin.host?.lowercased(),
              proxy.user == nil, proxy.password == nil, ["http","https"].contains(proxy.scheme ?? "") else { throw QXLError.configuration }
        try VVParser.validateTransport(host:host,tlsPort:port,proxyURL:proxy,hostSubject:subject,ticket:pw)
        let profile = try ConnectionProfile(title:"\(target.node) / VM \(target.vmid)", host:host,tlsPort:port,proxyURL:proxy,
           caPEM:VVParser.validatedCA(ca.replacingOccurrences(of:#"\n"#,with:"\n")),hostSubject:subject,ticket:.init(pw),
           deleteSourceFile:false,toggleFullscreen:HotKeyParser.parse("Shift+F11"),releaseCursor:HotKeyParser.parse("Ctrl+Alt+R"),
           secureAttention:HotKeyParser.parse("Ctrl+Alt+Ins"),unknownFieldNames:[],sourceIdentity:nil)
        boundHardware = hardware
        return (profile,hardware.uuid)
    }

    func inspect(expected: UUID) async throws -> QXLPreflight {
        guard !busy else { throw QXLError.unavailable }
        busy = true; permit = nil; defer { busy = false }
        let hardware = try await identity()
        guard hardware.uuid == expected, hardware.platform == .windows,
              boundHardware == nil || boundHardware == hardware else { throw QXLError.configuration }
        var state = try await check(vm:expected,install:false,adapter:hardware.adapter)
        let id = UUID()
        if state == hardware.adapter.ready && !attemptedInstall { permit = (id,hardware,.driver,.now + .seconds(90)) }
        if state == .virtioActiveMissing, hardware.adapter == .virtio, hardware == boundHardware {
            state = try await check(vm:expected,install:false,adapter:.virtio,action:.service)
            if state == .serviceReady && !attemptedService { permit = (id,hardware,.service,.now + .seconds(90)) }
        }
        return QXLPreflight(state:state,permit:permit?.id)
    }

    func confirm(_ id: UUID, stillActive: @escaping @Sendable () async -> Bool = { true }) async throws -> QXLResult {
        guard !busy, let grant = permit, grant.id == id, grant.until >= .now else { throw QXLError.expired }
        busy = true; permit = nil; defer { busy = false }
        let hardware = try await identity()
        guard hardware == grant.subject else { throw QXLError.configuration }
        try Task.checkCancellation()
        guard await stillActive() else { throw QXLError.expired }
        if grant.action == .service {
            guard !attemptedService, hardware == boundHardware, hardware.adapter == .virtio,
                  try await check(vm:hardware.uuid,install:false,adapter:.virtio,action:.service) == .serviceReady,
                  try await identity() == hardware else { throw QXLError.expired }
            try Task.checkCancellation()
            guard await stillActive(), hardware == boundHardware, grant.until >= .now else { throw QXLError.expired }
            attemptedService = true
            do {
                let result = try await check(vm:hardware.uuid,install:true,adapter:.virtio,action:.service)
                guard result == .serviceInstalled else { return result }
                guard try await identity() == hardware, try await check(vm:hardware.uuid,install:false,adapter:.virtio) == .virtioActiveRunning else { throw QXLError.uncertain }
                return result
            } catch { throw QXLError.uncertain }
        }
        guard !attemptedInstall, grant.until >= .now else { throw QXLError.expired }
        attemptedInstall = true
        do { return try await check(vm:grant.subject.uuid,install:true,adapter:grant.subject.adapter) } catch { throw QXLError.uncertain }
    }

    func managedPlatform() -> DisplayRepairPlatform? { boundHardware?.platform }

    func inspectLinux(expected: UUID, payload: LinuxRepairPayload) async throws -> LinuxRepairPreflight {
        guard !busy else { throw QXLError.unavailable }
        busy = true; linuxPermit = nil; defer { busy = false }
        let subject = try await identity()
        guard subject.platform == .linuxQXL, subject.uuid == expected,
              subject == boundHardware else { throw QXLError.configuration }
        let report = try await linuxCheck(subject, payload: payload, confirmedSession: nil)
        if !attemptedInstall, (report.state == .absent || report.state == .partial),
           let desktop = report.session, let uid = report.uid {
            linuxPermit = (UUID(), subject, desktop, uid, .now + .seconds(90))
        }
        return LinuxRepairPreflight(state:report.state,uid:report.uid,permit:linuxPermit?.id)
    }

    func confirmLinux(_ id: UUID, payload: LinuxRepairPayload,
                      stillActive: @escaping @Sendable () async -> Bool) async throws -> LinuxRepairState {
        guard !busy, !attemptedInstall, let grant = linuxPermit, grant.id == id,
              grant.until >= .now else { throw QXLError.expired }
        busy = true; linuxPermit = nil; defer { busy = false }
        guard await stillActive() else { throw QXLError.expired }
        let current = try await identity()
        guard current == grant.subject, current == boundHardware else { throw QXLError.configuration }
        let before = try await linuxCheck(current,payload:payload,confirmedSession:nil)
        guard before.session == grant.desktop, before.uid == grant.uid,
              before.state == .absent || before.state == .partial else { throw QXLError.expired }
        try Task.checkCancellation()
        guard await stillActive(), grant.until >= .now else { throw QXLError.expired }
        attemptedInstall = true
        do {
            let action = try await linuxCheck(current,payload:payload,confirmedSession:grant.desktop)
            guard action.state == .configured, action.session == grant.desktop, action.uid == grant.uid,
                  try await identity() == current else { throw QXLError.uncertain }
            let after = try await linuxCheck(current,payload:payload,confirmedSession:nil)
            guard after == action else { throw QXLError.uncertain }
            return .configured
        } catch { throw QXLError.uncertain }
    }

    private func linuxCheck(_ subject: Hardware, payload: LinuxRepairPayload,
                            confirmedSession: String?) async throws -> LinuxRepairReport {
        let launched = try await call("agent/exec",post:payload.request(vm:subject.uuid,session:confirmedSession))
        guard let pid = launched["pid"] as? Int, (1...Int(Int32.max)).contains(pid) else { throw QXLError.unavailable }
        let until = ContinuousClock.now + .seconds(30)
        repeat {
            try Task.checkCancellation()
            let reply = try await call("agent/exec-status",query:[.init(name:"pid",value:String(pid))])
            guard let exited = reply["exited"] as? NSNumber, [0,1].contains(exited.intValue) else { throw QXLError.unavailable }
            if exited.intValue == 1 {
                guard reply["signal"] == nil, reply["exitcode"] as? Int == 0,
                      let text = reply["out-data"] as? String else { throw QXLError.unavailable }
                return try LinuxRepairReport(json:text)
            }
            try await Task.sleep(for:.milliseconds(350))
        } while ContinuousClock.now < until
        throw QXLError.unavailable
    }

    private func check(vm:UUID, install:Bool, adapter:QXLAdapter, action:Action = .driver) async throws -> QXLResult {
        var command = QXLGuestCheck.command(uuid:vm,install:install,adapter:adapter)
        if action == .service {
            guard adapter == .virtio else { throw QXLError.unsupported }
            command[command.count - 1] = QXLGuestCheck.serviceScript(uuid:vm,install:install)
        }
        let launched = try await call("agent/exec",post:["command":command])
        guard let pid = launched["pid"] as? Int, pid > 0, pid <= Int(Int32.max) else { throw QXLError.unavailable }
        let until = ContinuousClock.now + .seconds(120)
        repeat {
            try Task.checkCancellation()
            let r = try await call("agent/exec-status",query:[.init(name:"pid",value:String(pid))])
            guard let exited = r["exited"] as? NSNumber, [0,1].contains(exited.intValue) else { throw QXLError.unavailable }
            if exited.intValue == 1 {
                guard r["signal"] == nil, let code = r["exitcode"] as? Int else { return .unknown }
                if action == .driver && (51...55).contains(code) { return .unknown }
                if action == .service {
                    let allowed = [31,32,33,34,38,39,42,43,45,52,53,54] + (install ? [37,55] : [51])
                    guard allowed.contains(code) else { return .unknown }
                }
                return adapter.validate(QXLResult(exitCode:code))
            }
            try await Task.sleep(for:.seconds(1))
        } while ContinuousClock.now < until
        throw QXLError.unavailable
    }
}
