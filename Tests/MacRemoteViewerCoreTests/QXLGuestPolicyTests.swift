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
        for (adapter,install) in [(QXLAdapter.qxl,false),(.qxl,true),(.virtio,false),(.virtio,true)] {
            let p=Process(), pipe=Pipe()
            p.executableURL=try shell()
            p.arguments=["-NoProfile","-NonInteractive","-Command",
                "$tokens=$null;$errors=$null;$null=[System.Management.Automation.Language.Parser]::ParseInput([Console]::In.ReadToEnd(),[ref]$tokens,[ref]$errors);if($errors.Count){exit 1};exit 0"]
            p.standardInput=pipe
            try p.run()
            try pipe.fileHandleForWriting.write(contentsOf:Data(QXLGuestCheck.command(uuid:uuid,install:install,adapter:adapter).last!.utf8))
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
        let hardware="VEN_1AF4&DEV_1050&SUBSYS_11001AF4&REV_01"
        let gpu=mock.replacingOccurrences(of:"VEN_1B36&DEV_0100&SUBSYS_11001AF4",with:hardware)
            .replacingOccurrences(of:"QxlDod",with:"VioGpuDod").replacingOccurrences(of:"10.0.0.21000",with:"100.103.104.30200")
            .replacingOccurrences(of:"26100",with:"26200")
            .replacingOccurrences(of:"default {throw",with:"'Win32_Service' {return @{State='Running';StartMode='Auto'}};default {throw")
        let virtio=QXLGuestCheck.command(uuid:uuid,install:false,adapter:.virtio).last!
        for (fixture,script,status) in [(gpu,readOnly,32),(mock,virtio,32),(gpu,virtio,42),
                    (gpu.replacingOccurrences(of:"State='Running'",with:"State='Stopped'"),virtio,43),
                    (gpu.replacingOccurrences(of:"return @{State='Running';StartMode='Auto'}",with:"return @()"),virtio,44),
                    (gpu.replacingOccurrences(of:"return @{State='Running';StartMode='Auto'}",with:"throw 'test-denied'"),virtio,45),
                    (gpu.replacingOccurrences(of:"Service='VioGpuDod'",with:"Service='BasicDisplay'").replacingOccurrences(of:"26200",with:"19045"),virtio,38),
                    (gpu.replacingOccurrences(of:"REV_01",with:"REV_11"),virtio,32)] {
            let p=Process();p.executableURL=try shell();p.arguments=["-NoProfile","-NonInteractive","-Command",fixture+"\n"+script]
            try p.run();p.waitUntilExit();XCTAssertEqual(p.terminationStatus,Int32(status))
        }
        for (fixture,status) in [(mock,22), (mock.replacingOccurrences(of:"1B36",with:"FFFF"),32),
                                 (mock.replacingOccurrences(of:"Service='QxlDod'",with:"Service='BasicDisplay'"),38),
                                 (mock.replacingOccurrences(of:"12345678-1234",with:"00000000-0000"),31)] {
            let p=Process();p.executableURL=try shell()
            p.arguments=["-NoProfile","-NonInteractive","-Command",fixture + "\n" + readOnly]
            try p.run();p.waitUntilExit();XCTAssertEqual(p.terminationStatus,Int32(status))
        }
        // Exercise the complete *read-only* package/consent boundary using synthetic CIM
        // and media metadata. Neither test nor app connects to a VM here.
        let testRoot=FileManager.default.temporaryDirectory.resolvingSymlinksInPath().appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at:testRoot.appendingPathComponent("viogpudo/w11/amd64"),withIntermediateDirectories:true)
        defer { try? FileManager.default.removeItem(at:testRoot) }
        let quoted=testRoot.path.replacingOccurrences(of:"'",with:"''")
        let optical = "@([pscustomobject]@{DriveType=[IO.DriveType]::CDRom;IsReady=$true;RootDirectory=[IO.DirectoryInfo]'\(quoted)'})"
        let mediaCheck = virtio.replacingOccurrences(of:"[IO.DriveInfo]::GetDrives()",with:optical)
        let unchanged = gpu.replacingOccurrences(of:"Service='VioGpuDod'",with:"Service='BasicDisplay'")
        let stubs = #"""
        function Test-Path($LiteralPath,$PathType){return $true};
        function Get-Item($LiteralPath){return @{Attributes=0;Length=1000}};
        function Get-FileHash($LiteralPath,$Algorithm){return @{Hash=$digests[(Split-Path $LiteralPath -Leaf)]}};
        function Get-AuthenticodeSignature($LiteralPath){
          $cert=[pscustomobject]@{};
          Add-Member -InputObject $cert -MemberType ScriptMethod -Name GetNameInfo -Value { return 'Microsoft Windows Hardware Compatibility Publisher' };
          return @{Status='Valid';SignerCertificate=$cert}
        };
        """#
        for (media,status) in [(stubs,41),
                (stubs.replacingOccurrences(of:"Status='Valid'",with:"Status='NotTrusted'"),34),
                (stubs.replacingOccurrences(of:"Microsoft Windows Hardware Compatibility Publisher",with:"Another signer"),34),
                (stubs.replacingOccurrences(of:"Hash=$digests[(Split-Path $LiteralPath -Leaf)]",with:"Hash='broken'"),34)] {
            let p=Process();p.executableURL=try shell();p.arguments=["-NoProfile","-NonInteractive","-Command",unchanged+"\n"+media+"\n"+mediaCheck]
            try p.run();p.waitUntilExit();XCTAssertEqual(p.terminationStatus,Int32(status))
        }
    }
}
