import XCTest
@testable import MacRemoteViewerCore

private actor RepairGuest {
    let vm = UUID(uuidString: "12345678-1234-4ABC-8ABC-1234567890AB")!
    var phase = "absent"
    var fingerprint = String(repeating: "a", count: 64)
    var vga = "qxl,memory=64"
    var operations: [String] = []
    func changeDesktop() { fingerprint = String(repeating: "b", count: 64) }
    func changeHardware() { vga="type=qxl,memory=128" }
    func countWrites() -> Int { operations.filter { $0 == "install" }.count }
    func steps() -> [String] { operations }

    func respond(_ request: URLRequest) throws -> Data {
        let payload: [String: Any]
        switch request.url?.lastPathComponent {
        case "config": payload = ["vga":vga,"smbios1":"uuid="+vm.uuidString]
        case "get-osinfo": payload = ["result":["id":"kali","machine":"x86_64"]]
        case "spiceproxy":
            let local = URL(fileURLWithPath:#filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Fixtures/valid-spice.vv")
            let ca = try XCTUnwrap(String(contentsOf:local,encoding:.utf8).components(separatedBy:"\n").first { $0.hasPrefix("ca=") })
            payload = ["type":"spice","tls-port":61001,"host":"pve.example.test","password":"synthetic-profile","ca":String(ca.dropFirst(3)),
                       "host-subject":"CN=pve.example.test","proxy":"http://pve.example:3128"]
        case "exec":
            let fields = try XCTUnwrap(try JSONSerialization.jsonObject(with: request.httpBody!) as? [String:Any])
            let command = try XCTUnwrap(fields["command"] as? [String])
            XCTAssertEqual(Array(command.prefix(3)),["/usr/bin/python3","-I","-c"])
            XCTAssertEqual(Array(command[4...5]),["--managed",command[5]])
            XCTAssertEqual(command[6],"--vm"); XCTAssertEqual(command[7],vm.uuidString)
            XCTAssertNotNil(Data(base64Encoded:try XCTUnwrap(fields["input-data"] as? String)))
            operations.append(command[5])
            if command[5] == "install" {
                XCTAssertEqual(Array(command.suffix(2)),["--session",fingerprint]);phase="configured"
            } else { XCTAssertEqual(command.count,8) }
            payload = ["pid":42]
        case "exec-status":
            let report = ["version":1,"state":phase,"session":fingerprint,"uid":1000] as [String:Any]
            payload = ["exited":1,"exitcode":0,"out-data":String(decoding:try JSONSerialization.data(withJSONObject:report),as:UTF8.self)]
        default: throw QXLError.unavailable
        }
        return try JSONSerialization.data(withJSONObject:["data":payload])
    }
}

final class LinuxDisplayRepairTests: XCTestCase {
    private func setup() throws -> (QXLManagement,RepairGuest,LinuxRepairPayload) {
        let guest = RepairGuest()
        let target = try QXLTarget(origin:"https://pve.example:8006",node:"pve",vmid:"104",tokenID:"owner@pve!repair")
        let api = try QXLManagement(target:target,secret:"synthetic-credential",send:{ try await guest.respond($0) })
        let root = URL(fileURLWithPath:#filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let payload = try LinuxRepairPayload(installer: Data(contentsOf:root.appendingPathComponent("GuestTools/install_qxl_preferred.py")),
                                             helper: Data(contentsOf:root.appendingPathComponent("GuestTools/qxl_preferred.py")))
        return (api,guest,payload)
    }
    func testBindingAndFreshCheckBeforeSingleWriteAndIndependentRecheck() async throws {
        let (api,guest,payload) = try setup()
        do { _ = try await api.inspectLinux(expected:guest.vm,payload:payload); XCTFail("not bound") } catch {}
        _ = try await api.openManagedSession()
        let check = try await api.inspectLinux(expected:guest.vm,payload:payload)
        XCTAssertEqual(check.state,.absent)
        let pre = await guest.steps()
        XCTAssertEqual(pre,["probe"])
        let permit = try XCTUnwrap(check.permit)
        let result = try await api.confirmLinux(permit,payload:payload,stillActive:{ true })
        XCTAssertEqual(result,.configured)
        do { _ = try await api.confirmLinux(permit,payload:payload,stillActive:{ true }); XCTFail("replayed") } catch {}
        let steps = await guest.steps()
        XCTAssertEqual(steps,["probe","probe","install","probe"])
    }
    func testChangedDesktopAndChangedHardwareRefuseBeforeWrite() async throws {
        for desktop in [true,false] {
            let (api,guest,payload) = try setup()
            _ = try await api.openManagedSession()
            let pre = try await api.inspectLinux(expected:guest.vm,payload:payload)
            if desktop { await guest.changeDesktop() } else { await guest.changeHardware() }
            do { _ = try await api.confirmLinux(try XCTUnwrap(pre.permit),payload:payload,stillActive:{ true }); XCTFail("target changed") } catch {}
            let writes = await guest.countWrites()
            XCTAssertEqual(writes,0)
        }
    }
    func testNoConfirmationForInactiveTabAndUnexpectedWireData() async throws {
        let (api,guest,payload) = try setup()
        _ = try await api.openManagedSession()
        let pre = try await api.inspectLinux(expected:guest.vm,payload:payload)
        do { _ = try await api.confirmLinux(try XCTUnwrap(pre.permit),payload:payload,stillActive:{ false }); XCTFail("inactive tab") } catch {}
        let writes = await guest.countWrites()
        XCTAssertEqual(writes,0)
        XCTAssertThrowsError(try LinuxRepairReport(json:#"{"version":1,"state":"configured","cmd":"do_not_read"}"#))
        XCTAssertThrowsError(try LinuxRepairPayload(installer:Data([1]),helper:Data([2])))
    }
}
