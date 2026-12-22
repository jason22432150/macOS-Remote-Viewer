import XCTest
@testable import MacRemoteViewerCore

private actor Fixture {
    let uuid = "12345678-1234-4ABC-8ABC-1234567890AB"
    var calls: [URLRequest] = []
    var codes = [21,22]
    var vga = "type=qxl,memory=64"
    func setVga(_ value:String) { vga = value }
    var changed = false
    var proxy = "http://pve.example:3128"
    func badProxy() { proxy = "http://not-the-api.example:3128" }
    func setCodes(_ value:[Int]) { codes = value }
    func replace() { changed = true }
    func respond(_ req: URLRequest) throws -> Data {
        calls.append(req)
        let path = req.url!.lastPathComponent
        var data: Any
        switch path {
        case "config": data = ["vga":vga, "smbios1":"uuid=" + (changed ? UUID().uuidString : uuid)]
        case "get-osinfo": data = ["result":["id":"mswindows","machine":"x86_64"]]
        case "spiceproxy":
            let file = URL(fileURLWithPath:#filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Fixtures/valid-spice.vv")
            let lines = try String(contentsOf:file,encoding:.utf8).components(separatedBy:"\n")
            let ca = try XCTUnwrap(lines.first { $0.hasPrefix("ca=") }.map { String($0.dropFirst(3)) })
            data = ["type":"spice", "tls-port":61001, "host":"pve.example.test", "password":"synthetic-profile",
                    "ca":ca,"host-subject":"CN=pve.example.test","proxy":proxy]
        case "exec": data = ["pid":42]
        case "exec-status": data = ["exited":1,"exitcode":codes.removeFirst()]
        default: throw QXLError.invalid
        }
        return try JSONSerialization.data(withJSONObject: ["data":data])
    }
    func count(_ endpoint: String) -> Int { calls.filter { $0.url?.lastPathComponent == endpoint }.count }
    func commandBodies() throws -> [[String]] {
        try calls.filter { $0.url?.lastPathComponent == "exec" }.map {
            try XCTUnwrap((JSONSerialization.jsonObject(with: $0.httpBody!) as? [String:Any])?["command"] as? [String])
        }
    }
}
final class QXLAPITests: XCTestCase {
    private func setup() throws -> (QXLManagement,Fixture,UUID) {
        let f=Fixture(), u=UUID(uuidString:"12345678-1234-4ABC-8ABC-1234567890AB")!
        let t=try QXLTarget(origin:"https://pve.example:8006",node:"node1",vmid:"104",tokenID:"user@pve!driver")
        return (try QXLManagement(target:t,secret:"synthetic-token",send:{ try await f.respond($0) }),f,u)
    }
    func testReadOnlyBeforeConfirmationAndNoReplay() async throws {
        let (api,f,u)=try setup()
        let check=try await api.inspect(expected:u)
        XCTAssertEqual(check.state,.ready)
        let permit=try XCTUnwrap(check.permit)
        let pre=try await f.commandBodies()
        XCTAssertEqual(pre.count,1); XCTAssertFalse(pre[0].joined().contains("/add-driver"))
        let result=try await api.confirm(permit)
        XCTAssertEqual(result,.active)
        do { _=try await api.confirm(permit); XCTFail("replay was allowed") } catch {}
        let all=try await f.commandBodies(); XCTAssertEqual(all.count,2); XCTAssertTrue(all.last!.joined().contains("/add-driver"))
    }
    func testProfileIssuedOnlyFromBoundOrigin() async throws {
        let (api,f,u)=try setup()
        let (profile,id)=try await api.openManagedSession()
        XCTAssertEqual(id,u); XCTAssertEqual(profile.proxyURL?.host,"pve.example")
        XCTAssertNil(profile.sourceIdentity); XCTAssertFalse(profile.deleteSourceFile)
        let count=await f.count("exec"); XCTAssertEqual(count,0)
        await f.badProxy()
        do { _=try await api.openManagedSession();XCTFail("cross-origin SPICE proxy accepted") } catch {}
    }
    func testAlreadyActiveUnsupportedAndUnknownCannotGrantInstall() async throws {
        for code in [22,31,32,33,34,35,36,37,38,999] {
            let (api,f,u)=try setup()
            await f.setCodes([code])
            let r=try await api.inspect(expected:u)
            XCTAssertNil(r.permit); XCTAssertEqual(r.state,QXLResult(exitCode:code))
        }
    }
    func testSelectionChangeCannotInstall() async throws {
        let (api,f,u)=try setup()
        let r=try await api.inspect(expected:u); let permit=try XCTUnwrap(r.permit)
        do { _=try await api.confirm(permit,stillActive:{false});XCTFail("background VM accepted") } catch {}
        let count=await f.count("exec"); XCTAssertEqual(count,1)
    }
    func testUnknownInstallStatusCannotRetryOnSameSession() async throws {
        let (api,f,u)=try setup()
        await f.setCodes([21,1,21])
        let r=try await api.inspect(expected:u); let permit=try XCTUnwrap(r.permit)
        let outcome=try await api.confirm(permit)
        XCTAssertEqual(outcome,.unknown)
        let next=try await api.inspect(expected:u); XCTAssertNil(next.permit)
    }
    func testVirtIOPermitBoundToItsExactDriver() async throws {
        let (api,f,u)=try setup()
        await f.setVga("virtio,memory=64"); await f.setCodes([41,42])
        let r=try await api.inspect(expected:u)
        XCTAssertEqual(r.state,.virtioReady)
        let permit=try XCTUnwrap(r.permit)
        let result=try await api.confirm(permit)
        XCTAssertEqual(result,.virtioActiveRunning)
        let commands=try await f.commandBodies()
        XCTAssertTrue(commands.allSatisfy{$0.last!.contains("viogpudo.inf") && !$0.last!.contains("qxldod.inf")})
    }
    func testServiceMaintenanceIsSeparateRevalidatedAndSingleUse() async throws {
        let (api,f,u)=try setup()
        await f.setVga("virtio")
        _ = try await api.openManagedSession()
        await f.setCodes([44,51,51,55,42])
        let report=try await api.inspect(expected:u)
        XCTAssertEqual(report.state,.serviceReady)
        let grant=try XCTUnwrap(report.permit)
        let before=try await f.commandBodies()
        XCTAssertFalse(before.joined().contains { $0.contains("ADDLOCAL=") })
        let after=try await api.confirm(grant)
        XCTAssertEqual(after,.serviceInstalled)
        do { _=try await api.confirm(grant); XCTFail("service permit replay") } catch {}
        let calls=try await f.commandBodies()
        XCTAssertEqual(calls.filter { $0.last!.contains("ADDLOCAL=") }.count,1)
        XCTAssertFalse(calls.contains { $0.last!.contains("/add-driver") })
    }
    func testServiceChangedStateRefusesWrite() async throws {
        let (api,f,u)=try setup()
        await f.setVga("virtio")
        _ = try await api.openManagedSession()
        await f.setCodes([44,51,43])
        let report=try await api.inspect(expected:u)
        do { _=try await api.confirm(try XCTUnwrap(report.permit)); XCTFail("changed service allowed") } catch {}
        let calls=try await f.commandBodies()
        XCTAssertFalse(calls.contains { $0.last!.contains("ADDLOCAL=") })
    }
    func testChangedGPUAfterConfirmationAndCrossDriverExitFailClosed() async throws {
        let (api,f,u)=try setup()
        await f.setVga("virtio"); await f.setCodes([21,41])
        let wrong=try await api.inspect(expected:u); XCTAssertNil(wrong.permit)
        let check=try await api.inspect(expected:u); let permit=try XCTUnwrap(check.permit)
        await f.setVga("qxl")
        do { _=try await api.confirm(permit);XCTFail("changed adapter accepted") } catch {}
        let count=await f.count("exec"); XCTAssertEqual(count,2)
    }
    func testReplacementVMRefusedBeforeMutation() async throws {
        let (api,f,u)=try setup()
        let check=try await api.inspect(expected:u)
        let permit=try XCTUnwrap(check.permit)
        await f.replace()
        do { _=try await api.confirm(permit); XCTFail("replacement accepted") } catch {}
        let count=await f.count("exec"); XCTAssertEqual(count,1)
    }
}
