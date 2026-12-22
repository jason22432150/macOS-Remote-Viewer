import XCTest
@testable import MacRemoteViewerCore

final class QXLInstallTests: XCTestCase {
    func testStrictManagementTarget() throws {
        let t = try QXLTarget(origin: "https://pve.example:8006", node: "pve-1", vmid: "110", tokenID: "user@pve!qxl")
        XCTAssertEqual(t.origin.absoluteString, "https://pve.example:8006")
        for bad in ["http://pve.example", "https://me@evil.test", "https://pve.example/path", "https://pve.example/?next=x", "https://pve.example/#x", "https://pve.example:0"] {
            XCTAssertThrowsError(try QXLTarget(origin: bad, node: "pve", vmid: "110", tokenID: "user@pve!qxl"))
        }
        for node in ["../other", "vm%2fother", "x?x", "pve\n", ""] {
            XCTAssertThrowsError(try QXLTarget(origin: "https://pve.test", node: node, vmid: "110", tokenID: "u@pve!t"))
        }
    }
    func testUnexpectedGuestOutputIsNotAnInstallSuccess() {
        XCTAssertEqual(QXLResult(exitCode: 0), .unknown)
        XCTAssertEqual(QXLResult(exitCode: 21), .ready)
        XCTAssertEqual(QXLResult(exitCode: 22), .active)
        XCTAssertEqual(QXLResult(exitCode: 31), .wrongGuest)
        XCTAssertEqual(QXLResult(exitCode: 3010), .unknown)
    }
    func testChecksIncludePinsAndNoRemoteDownloadsOrReboot() {
        let s = QXLGuestCheck.command(uuid: UUID(), install: true)
        XCTAssertTrue(s.joined().contains("ce760456db38bc2f4169cd347ee9bd18129440da6d87274e7e3cae4814b07ab3"))
        XCTAssertFalse(s.joined().contains("-ExecutionPolicy"))
        XCTAssertFalse(s.joined().contains("Invoke-WebRequest"))
        XCTAssertFalse(s.joined().contains("/reboot"))
        XCTAssertTrue(s.joined().contains("Get-AuthenticodeSignature"))
        XCTAssertFalse(QXLGuestCheck.command(uuid: UUID(), install: false).joined().contains("/add-driver"))
    }
}
