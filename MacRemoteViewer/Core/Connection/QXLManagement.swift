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
    private var boundAdapter: QXLAdapter?
    private var permit: (id: UUID, vm: UUID, adapter: QXLAdapter, until: ContinuousClock.Instant)?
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

    private func identity() async throws -> (uuid: UUID, adapter: QXLAdapter) {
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
        guard let result = os["result"] as? [String:Any], result["id"] as? String == "mswindows",
              ["x86_64","amd64"].contains((result["machine"] as? String)?.lowercased() ?? "") else { throw QXLError.unsupported }
        return (u,adapter)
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
        boundAdapter = hardware.adapter
        return (profile,hardware.uuid)
    }

    func inspect(expected: UUID) async throws -> QXLPreflight {
        guard !busy else { throw QXLError.unavailable }
        busy = true; permit = nil; defer { busy = false }
        let hardware = try await identity()
        guard hardware.uuid == expected, boundAdapter == nil || boundAdapter == hardware.adapter else { throw QXLError.configuration }
        let state = try await check(vm:expected,install:false,adapter:hardware.adapter)
        let id = UUID()
        if state == hardware.adapter.ready && !attemptedInstall { permit = (id,expected,hardware.adapter,.now + .seconds(90)) }
        return QXLPreflight(state:state,permit:permit?.id)
    }

    func confirm(_ id: UUID, stillActive: @escaping @Sendable () async -> Bool = { true }) async throws -> QXLResult {
        guard !busy, !attemptedInstall, let grant = permit, grant.id == id, grant.until >= .now else { throw QXLError.expired }
        busy = true; permit = nil; defer { busy = false }
        let hardware = try await identity()
        guard hardware.uuid == grant.vm, hardware.adapter == grant.adapter else { throw QXLError.configuration }
        try Task.checkCancellation()
        guard await stillActive() else { throw QXLError.expired }
        attemptedInstall = true
        do { return try await check(vm:grant.vm,install:true,adapter:grant.adapter) } catch { throw QXLError.uncertain }
    }

    private func check(vm:UUID, install:Bool, adapter:QXLAdapter) async throws -> QXLResult {
        let launched = try await call("agent/exec",post:["command":QXLGuestCheck.command(uuid:vm,install:install,adapter:adapter)])
        guard let pid = launched["pid"] as? Int, pid > 0, pid <= Int(Int32.max) else { throw QXLError.unavailable }
        let until = ContinuousClock.now + .seconds(120)
        repeat {
            try Task.checkCancellation()
            let r = try await call("agent/exec-status",query:[.init(name:"pid",value:String(pid))])
            guard let exited = r["exited"] as? NSNumber, [0,1].contains(exited.intValue) else { throw QXLError.unavailable }
            if exited.intValue == 1 {
                guard r["signal"] == nil, let code = r["exitcode"] as? Int else { return .unknown }
                return adapter.validate(QXLResult(exitCode:code))
            }
            try await Task.sleep(for:.seconds(1))
        } while ContinuousClock.now < until
        throw QXLError.unavailable
    }
}
