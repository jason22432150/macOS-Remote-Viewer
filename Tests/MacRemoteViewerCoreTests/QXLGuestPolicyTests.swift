import XCTest
@testable import MacRemoteViewerCore

/// Only synthetic CIM data. No VM, network, real CIM or installation is involved.
final class QXLGuestPolicyTests: XCTestCase {
    private let uuid = UUID(uuidString:"12345678-1234-4ABC-8ABC-1234567890AB")!

    private func shell() throws -> URL {
        let candidates = ["/opt/homebrew/bin/pwsh", "/usr/local/bin/pwsh"]
        guard let p = candidates.first(where:FileManager.default.isExecutableFile(atPath:)) else {
            throw XCTSkip("Optional PowerShell test runtime unavailable")
        }
        return URL(fileURLWithPath:p)
    }

    func testBothFixedScriptsParseWithoutExecutingThem() throws {
        for install in [false,true] {
            let p=Process(), pipe=Pipe()
            p.executableURL=try shell()
            p.arguments=["-NoProfile","-NonInteractive","-Command",
                "$tokens=$null;$errors=$null;$null=[System.Management.Automation.Language.Parser]::ParseInput([Console]::In.ReadToEnd(),[ref]$tokens,[ref]$errors);if($errors.Count){exit 1};exit 0"]
            p.standardInput=pipe
            try p.run()
            try pipe.fileHandleForWriting.write(contentsOf:Data(QXLGuestCheck.command(uuid:uuid,install:install).last!.utf8))
            try pipe.fileHandleForWriting.close()
            p.waitUntilExit(); XCTAssertEqual(p.terminationStatus,0)
        }
    }

    func testSyntheticGuestDecisionWithoutReadingAnyRealDevices() throws {
        let mock = #"""
        $env:PROCESSOR_ARCHITECTURE='AMD64';
        function Get-CimInstance($class,$Filter) {
          switch($class) {
            'Win32_ComputerSystemProduct' {return @{UUID='12345678-1234-4ABC-8ABC-1234567890AB'}}
            'Win32_OperatingSystem' {return @{ProductType=1;Version='10.0.26100';BuildNumber=26100}}
            'Win32_PnPEntity' {return @{PNPDeviceID='test';Present=$true;HardwareID=@('PCI\VEN_1B36&DEV_0100&SUBSYS_11001AF4');ConfigManagerErrorCode=0;Service='QxlDod'}}
            'Win32_PnPSignedDriver' {return @{DeviceID='test';IsSigned=$true;DriverVersion='10.0.0.21000'}}
            default {throw 'Unexpected mock query'}
          }
        };
        """#
        let readOnly=QXLGuestCheck.command(uuid:uuid,install:false).last!
        for (fixture,status) in [(mock,22), (mock.replacingOccurrences(of:"1B36",with:"FFFF"),32),
                                 (mock.replacingOccurrences(of:"Service='QxlDod'",with:"Service='BasicDisplay'"),38),
                                 (mock.replacingOccurrences(of:"12345678-1234",with:"00000000-0000"),31)] {
            let p=Process();p.executableURL=try shell()
            p.arguments=["-NoProfile","-NonInteractive","-Command",fixture + "\n" + readOnly]
            try p.run();p.waitUntilExit();XCTAssertEqual(p.terminationStatus,Int32(status))
        }
    }
}
