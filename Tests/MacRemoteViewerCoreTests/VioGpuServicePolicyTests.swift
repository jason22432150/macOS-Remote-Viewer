import XCTest
@testable import MacRemoteViewerCore

final class VioGpuServicePolicyTests: XCTestCase {
    func testGuestMsiDecisionsWithoutExecutingWindowsInstaller() throws {
        guard let pwsh=["/opt/homebrew/bin/pwsh","/usr/local/bin/pwsh"].first(where:FileManager.default.isExecutableFile(atPath:)) else {
            throw XCTSkip("PowerShell not available")
        }
        let header = #"""
        $ErrorActionPreference='Stop'
        function FixtureMsi($obj,$name,[object[]]$arguments) {
          switch($name){
            'ProductsEx' {if($case -eq 'product'){return};return @{Context=4;State=5}}
            'Context' {return 4}
            'State' {return 5}
            'PatchesEx' {if($case -eq 'patched'){return 'patch'};return}
            'InstallProperty' {
               switch($arguments[0]){
                 'Transforms' {if($case -eq 'transformed'){return 'transform'};return}
                 'VersionString' {if($case -eq 'version'){return '0.1.303'};return '0.1.302'}
                 'PackageCode' {if($case -eq 'package'){return 'other'};return '{8D9321CF-DF3E-46A5-BEFC-FEBA73A477AC}'}
               }
            }
            'Features' {return @('FE_viogpudo_driver','FE_viogpudo_service','storage','network')}
            'FeatureState' {
               switch($arguments[1]){
                 'FE_viogpudo_driver' {if($case -eq 'parent'){return 2};return 3}
                 'FE_viogpudo_service' {if($fixtureWrites -gt 0 -or $case -eq 'inconsistent'){return 3};return 2}
                 'network' {return 2}
                 'storage' {if($case -eq 'changedOther' -and $fixtureWrites -gt 0){return 2};return 3}
               }
            }
          };throw 'unmocked MSI read'
        }
        function InvokeFixtureInstaller($FilePath,$ArgumentList,[switch]$Wait,[switch]$PassThru) {
          if(($ArgumentList -join ' ') -cne '/i D:\virtio-win-gt-x64.msi ADDLOCAL=FE_viogpudo_service /qn /norestart REBOOT=ReallySuppress'){throw 'unexpected invocation'}
          $script:fixtureWrites++
          if($case -eq 'reboot'){return @{ExitCode=3010}}
          if($case -eq 'msierror'){return @{ExitCode=1603}}
          return @{ExitCode=0}
        }
        """#
        func fixture(_ install:Bool) throws -> String {
            var program=QXLGuestCheck.serviceScript(uuid:UUID(),install:install)
            // Replace only native OS/hardware/optical/hash/COM transport boundaries in this test.
            // The actual source still governs all MSI state, consent path, postflight and return values.
            let a=try XCTUnwrap(program.range(of:"function ReadDriver {"))
            let b=try XCTUnwrap(program.range(of:"$product=",range:a.upperBound..<program.endIndex))
            program.replaceSubrange(a.lowerBound..<b.lowerBound,with:"function ReadDriver {if($case -eq 'notRunning'){return 43};return 42};\n")
            let m=try XCTUnwrap(program.range(of:"$media=@("))
            let n=try XCTUnwrap(program.range(of:"if($media.Count",range:m.upperBound..<program.endIndex))
            program.replaceSubrange(m.lowerBound..<n.lowerBound,with:#"$media=@('D:\virtio-win-gt-x64.msi');if($case -eq 'multimedia'){$media+=@('E:\virtio-win-gt-x64.msi')};"#)
            let lock=try XCTUnwrap(program.range(of:"$lock=[IO.File]::Open"))
            let e=try XCTUnwrap(program.range(of:"try {",range:lock.upperBound..<program.endIndex))
            program.replaceSubrange(lock.lowerBound..<e.lowerBound,with:"$lock=[IO.MemoryStream]::new();")
            let comStart=try XCTUnwrap(program.range(of:"function MsiProperty("))
            let comEnd=try XCTUnwrap(program.range(of:"function Features {",range:comStart.upperBound..<program.endIndex))
            program.replaceSubrange(comStart.lowerBound..<comEnd.lowerBound,with:"function MsiProperty($obj,$name,[object[]]$arguments){ FixtureMsi $obj $name $arguments };\n")
            program=program.replacingOccurrences(of:"(Get-FileHash -InputStream $lock -Algorithm SHA256).Hash",with:"$(if($case -eq 'hash'){'bad'}else{$pin})")
                .replacingOccurrences(of:"New-Object -ComObject WindowsInstaller.Installer",with:"@{}")

                .replacingOccurrences(of:"Join-Path ([Environment]::SystemDirectory) 'msiexec.exe'",with:"'MSI fixture only'")
                .replacingOccurrences(of:"Start-Process -FilePath",with:"InvokeFixtureInstaller -FilePath")
                .replacingOccurrences(of:#"\bexit\b"#,with:"return",options:.regularExpression)
            XCTAssertFalse(program.contains("Start-Process"))
            return program
        }
        let checks=[("ok",51),("product",52),("version",52),("package",52),("patched",52),("transformed",52),("parent",54),("inconsistent",54),("multimedia",33),("hash",34)]
        let actions=[("ok",55,1),("changedOther",54,1),("notRunning",54,1),("msierror",39,1),("reboot",37,1),("inconsistent",54,0),("hash",34,0),("version",52,0)]
        var script=header+"\nfunction Check {\n"+(try fixture(false))+"\n}\nfunction Apply {\n"+(try fixture(true))+"\n}\n"
        for (label,expected) in checks {
            script+="\n$case='\(label)';$script:fixtureWrites=0;$got=Check;if($got -ne \(expected) -or $fixtureWrites -ne 0){throw \"Check \(label): $got, writes $fixtureWrites\"};"
        }
        for (label,expected,writes) in actions {
            script+="\n$case='\(label)';$script:fixtureWrites=0;$got=Apply;if($got -ne \(expected) -or $fixtureWrites -ne \(writes)){throw \"Apply \(label): $got, writes $fixtureWrites\"};"
        }
        let file=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString+".ps1")
        try Data(script.utf8).write(to:file);defer{try? FileManager.default.removeItem(at:file)}
        let p=Process();p.executableURL=URL(fileURLWithPath:pwsh);p.arguments=["-NoLogo","-NoProfile","-NonInteractive","-File",file.path]
        try p.run();p.waitUntilExit();XCTAssertEqual(p.terminationStatus,0)
    }
}

