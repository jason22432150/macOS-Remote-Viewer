import Foundation

/// An explicitly configured PVE endpoint; never created from an imported .vv or an MCP request.
struct QXLTarget: Equatable, Sendable {
    let origin: URL
    let node: String
    let vmid: Int
    let tokenID: String
    var account: String { "\(origin.absoluteString)/\(node)/\(vmid)#\(tokenID)" }
    init(origin: String, node: String, vmid: String, tokenID: String) throws {
        guard origin.utf8.count <= 300, origin.unicodeScalars.allSatisfy({ $0.value > 32 && $0.value < 127 }),
              !origin.contains("%"), !origin.contains("\\"),
              var c = URLComponents(string: origin), c.scheme == "https", let h = c.host, !h.isEmpty,
              c.user == nil, c.password == nil, c.query == nil, c.fragment == nil,
              c.path == "" || c.path == "/", c.port.map({ (1...65535).contains($0) }) ?? true,
              node.utf8.allSatisfy({ (33...126).contains($0) }), tokenID.utf8.allSatisfy({ (33...126).contains($0) }),
              node.range(of: #"^[A-Za-z0-9][A-Za-z0-9.-]{0,62}$"#, options: .regularExpression) != nil,
              !node.contains(".."), let id = Int(vmid), String(id) == vmid, (100...999999999).contains(id),
              tokenID.range(of: #"^[A-Za-z0-9_.-]{1,64}@[A-Za-z0-9.-]{1,64}![A-Za-z0-9_.-]{1,64}$"#, options: .regularExpression) != nil,
              !tokenID.lowercased().hasPrefix("root@") else { throw QXLError.invalid }
        c.path = ""
        guard let url = c.url else { throw QXLError.invalid }
        self.origin = url; self.node = node; self.vmid = id; self.tokenID = tokenID
    }
}

enum QXLError: Error, Equatable { case invalid, unavailable, denied, configuration, unsupported, uncertain, expired }
enum QXLResult: Equatable {
    case ready, active, wrongGuest, noQXL, media, signature, conflict, unsupportedPackage, staged, reboot, unknown
    init(exitCode: Int) {
        self = [21: .ready, 22: .active, 31: .wrongGuest, 32: .noQXL, 33: .media,
                34: .signature, 35: .conflict, 36: .staged, 37: .reboot, 38: .unsupportedPackage][exitCode] ?? .unknown
    }
}

struct QXLGuestCheck {
    // Only build these two fixed operations. No custom executable, command, path, script input or URL.
    // The only dynamic bytes are Foundation's canonical UUID. Media stays read-only, and the
    // Windows PnP subsystem makes the final binding / signature / ranking decision.
    static func command(uuid: UUID, install: Bool) -> [String] {
        var code = #"""
        $ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';
        try {
        $bios=(Get-CimInstance Win32_ComputerSystemProduct).UUID;
        if(([Guid]$bios) -ne ([Guid]'TARGET-UUID')){exit 31};
        $os=Get-CimInstance Win32_OperatingSystem;
        if($os.ProductType -ne 1 -or [version]$os.Version -lt [version]'10.0.14393' -or ([version]$os.Version).Major -ne 10 -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64'){exit 31};
        $hw='PCI\VEN_1B36&DEV_0100&SUBSYS_11001AF4';
        function Device { @(Get-CimInstance Win32_PnPEntity -Filter "PNPClass='Display'" | Where-Object {$_.Present -eq $true -and $_.HardwareID -contains $hw}) };
        function Active($d) {
          $signed=@(Get-CimInstance Win32_PnPSignedDriver -Filter "DeviceClass='DISPLAY'" | Where-Object {$_.DeviceID -eq $d.PNPDeviceID -and $_.IsSigned -eq $true});
          return ($d.Service -eq 'QxlDod' -and $d.ConfigManagerErrorCode -eq 0 -and $signed.Count -eq 1 -and [version]$signed[0].DriverVersion -ge [version]'10.0.0.21000');
        };
        $dev=@(Device); if($dev.Count -ne 1){exit 32};
        if(Active $dev[0]){exit 22};
        if(([int]$os.BuildNumber -lt 14393) -or ([int]$os.BuildNumber -gt 19045)){exit 38};
        if($dev[0].Service -and $dev[0].Service -notin @('BasicDisplay','VgaSave','QxlDod')){exit 35};
        if($dev[0].Service -eq 'QxlDod'){exit 35};
        $digests=@{'qxldod.inf'='ce760456db38bc2f4169cd347ee9bd18129440da6d87274e7e3cae4814b07ab3';'qxldod.cat'='2d8411beb9c58ea117c34c59cecd2c0f8df0780b13120cbf6e07b966c415ba13';'qxldod.sys'='1b2f517044d5349c6e338c8a035274d1a423c129f376208a8702568812bcff8e'};
        $found=@();
        foreach($cd in [IO.DriveInfo]::GetDrives()){
          if($cd.DriveType -ne [IO.DriveType]::CDRom -or !$cd.IsReady){continue};
          $dirs=@('w10\amd64','qxldod\w10\amd64');
          foreach($rel in $dirs){
            $p=Join-Path $cd.RootDirectory.FullName $rel;
            if(!(Test-Path -LiteralPath (Join-Path $p 'qxldod.inf') -PathType Leaf)){continue};
            $ok=$true; $dir=[IO.DirectoryInfo]$p;
            while($null -ne $dir){if($dir.Attributes -band [IO.FileAttributes]::ReparsePoint){$ok=$false};$dir=$dir.Parent};
            foreach($f in $digests.Keys){$file=Join-Path $p $f;
              if(!(Test-Path -LiteralPath $file -PathType Leaf)){$ok=$false;break};
              $info=Get-Item -LiteralPath $file;
              if(($info.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $info.Length -gt 200000 -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $digests[$f]){$ok=$false;break}
            };
            if(!$ok){exit 34};
            $sig=Get-AuthenticodeSignature -LiteralPath (Join-Path $p 'qxldod.cat');
            if($sig.Status -ne 'Valid'){exit 34};
            $found+=,(Join-Path $p 'qxldod.inf')
          }
        };
        if($found.Count -ne 1){exit 33};
        """#
        code = code.replacingOccurrences(of: "TARGET-UUID", with: uuid.uuidString)
        if install {
            code += #"""

            $null=& (Join-Path ([Environment]::SystemDirectory) 'pnputil.exe') /add-driver $found[0] /install;
            $rc=$LASTEXITCODE;
            if($rc -eq 3010){exit 37}; if($rc -ne 0){exit 39};
            $after=@(Device); if($after.Count -eq 1 -and (Active $after[0])){exit 22};exit 36;
            """#
        } else {
            code += "exit 21;"
        }
        code += "}catch{exit 39}"
        return [#"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"#, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", code]
    }
}
