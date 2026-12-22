import CryptoKit
import Foundation

enum DisplayRepairPlatform: Sendable { case windows, linuxQXL }
enum LinuxRepairState: String, Equatable, Sendable { case absent, partial, configured, agentUnavailable, unavailable }
struct LinuxRepairPreflight: Sendable {
    let state: LinuxRepairState
    let uid: Int?
    let permit: UUID?
}

struct LinuxRepairPayload: Sendable {
    static let installerDigest = "bae64f27b784c0e9296a9e2826864312264cd0797f3a9823670d5fea6a47ca3b"
    static let helperDigest = "ed5bc58b78c9a30769c9d35a192a85d2b32e10d9a0ca3c2339804af8db9ebc0e"
    private let source: String
    private let encoded: String

    init(installer: Data, helper: Data) throws {
        func digest(_ data: Data) -> String { SHA256.hash(data: data).map { String(format:"%02x", Int($0)) }.joined() }
        guard (1...32768).contains(installer.count), (1...32768).contains(helper.count),
              digest(installer) == Self.installerDigest, digest(helper) == Self.helperDigest,
              let text = String(data:installer,encoding:.utf8) else { throw QXLError.configuration }
        source = text
        encoded = helper.base64EncodedString()
    }

    func request(vm: UUID, session: String?) -> [String:Any] {
        var command = ["/usr/bin/python3","-I","-c",source,"--managed",session == nil ? "probe" : "install",
                       "--vm",vm.uuidString]
        if let session { command += ["--session",session] }
        return ["command":command,"input-data":encoded]
    }
}

struct LinuxRepairReport: Equatable, Sendable {
    let state: LinuxRepairState
    let session: String?
    let uid: Int?

    init(json: String) throws {
        struct Wire: Decodable { let version:Int; let state:String; let session:String?; let uid:Int? }
        guard (1...512).contains(json.utf8.count),
              let fields = try JSONSerialization.jsonObject(with:Data(json.utf8)) as? [String:Any],
              Set(fields.keys).isSubset(of:["version","state","session","uid"]),
              let parsed = try? JSONDecoder().decode(Wire.self,from:Data(json.utf8)),
              parsed.version == 1,
              let state = LinuxRepairState(rawValue:parsed.state) else { throw QXLError.unavailable }
        if state == .unavailable {
            guard parsed.session == nil, parsed.uid == nil else { throw QXLError.unavailable }
        } else {
            guard let token = parsed.session, token.utf8.count == 64,
                  token.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
                  let uid = parsed.uid, (1000...999999999).contains(uid) else { throw QXLError.unavailable }
        }
        self.state = state
        self.session = parsed.session
        self.uid = parsed.uid
    }
}
