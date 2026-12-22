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
    case virtioReady, virtioActiveRunning, virtioActiveStopped, virtioActiveMissing, virtioActiveUnknown
    case serviceReady, serviceUnsupported, serviceAdmin, serviceInconsistent, serviceInstalled
    case ready, active, wrongGuest, noQXL, media, signature, conflict, unsupportedPackage, staged, reboot, unknown
    init(exitCode: Int) {
        self = [21: .ready, 22: .active, 31: .wrongGuest, 32: .noQXL, 33: .media,
                34: .signature, 35: .conflict, 36: .staged, 37: .reboot, 38: .unsupportedPackage, 41: .virtioReady, 42: .virtioActiveRunning,
                43: .virtioActiveStopped, 44: .virtioActiveMissing, 45: .virtioActiveUnknown,
                51: .serviceReady, 52: .serviceUnsupported, 53: .serviceAdmin, 54: .serviceInconsistent, 55: .serviceInstalled][exitCode] ?? .unknown
    }
}

/// Only explicitly supported PVE display types. Never guessed from a session title or a guest label.
enum QXLAdapter: Equatable, Sendable {
    case qxl, virtio

    var ready: QXLResult { self == .qxl ? .ready : .virtioReady }

    func validate(_ result: QXLResult) -> QXLResult {
        switch result {
        case .active, .ready: return self == .qxl ? result : .unknown
        case .virtioReady, .virtioActiveRunning, .virtioActiveStopped, .virtioActiveMissing, .virtioActiveUnknown:
            return self == .virtio ? result : .unknown
        default: return result
        }
    }

    // Fixed program fragments selected only by this closed enum, never from the guest, UI or network.
    var definition: String {
        switch self {
        case .qxl:
            return #"""
            $family='PCI\VEN_1B36&DEV_0100';$hw=$family+'&SUBSYS_11001AF4';
            $svc='QxlDod';$minimum=[version]'10.0.0.21000';$minBuild=14393;$maxBuild=19045;$readyCode=21;
            $dirs=@('w10\amd64','qxldod\w10\amd64');$inf='qxldod.inf';$cat='qxldod.cat';
            $digests=@{'qxldod.inf'='ce760456db38bc2f4169cd347ee9bd18129440da6d87274e7e3cae4814b07ab3';'qxldod.cat'='2d8411beb9c58ea117c34c59cecd2c0f8df0780b13120cbf6e07b966c415ba13';'qxldod.sys'='1b2f517044d5349c6e338c8a035274d1a423c129f376208a8702568812bcff8e'};
            function ActiveCode { return 22 };
            """#
        case .virtio:
            return #"""
            $family='PCI\VEN_1AF4&DEV_1050';$hw=$family+'&SUBSYS_11001AF4&REV_01';
            $svc='VioGpuDod';$minimum=[version]'100.103.104.30200';$minBuild=22000;$maxBuild=26200;$readyCode=41;
            $dirs=@('viogpudo\w11\amd64');$inf='viogpudo.inf';$cat='viogpudo.cat';
            $digests=@{'viogpudo.inf'='be012d9ed48645bb966483bf15e70cdf5eb0f84bd3bbeb1f4d4aec2d096d5c0d';'viogpudo.cat'='f6803e01dedd4168a8fa0e4caa11fa93b4150735c4d32f4a9369c9758e57ae20';'viogpudo.sys'='adb624a34dc1b6519af0601268af7c1e3e8972c16c69467f6e3144e66b67f5e1'};
            function ActiveCode {
              try {
                $service=@(Get-CimInstance Win32_Service -Filter "Name='VioGpuSrv'");
                if($service.Count -eq 0){return 44};
                if($service.Count -ne 1){return 45};
                if($service[0].State -eq 'Running' -and $service[0].StartMode -eq 'Auto'){return 42};
                if($service[0].State -eq 'Stopped' -or $service[0].StartMode -in 'Manual','Disabled'){return 43};return 45
              } catch {return 45}
            };
            """#
        }
    }
}

struct QXLGuestCheck {
    // Only build these two fixed operations. No custom executable, command, path, script input or URL.
    // The only dynamic bytes are Foundation's canonical UUID. Media stays read-only, and the
    // Windows PnP subsystem makes the final binding / signature / ranking decision.
    static func command(uuid: UUID, install: Bool, adapter: QXLAdapter = .qxl) -> [String] {
        [#"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"#, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", fixedScript(uuid: uuid, install: install, adapter: adapter)]
    }

    /// nil is used only by the packaged local Windows program, which binds its own SMBIOS UUID.
    static func fixedScript(uuid: UUID?, install: Bool, adapter: QXLAdapter) -> String {
        var code = #"""
        $ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';
        try {
        $bios=(Get-CimInstance Win32_ComputerSystemProduct).UUID;
        if(([Guid]$bios) -ne (TARGET-UUID)){exit 31};
        $os=Get-CimInstance Win32_OperatingSystem;
        if($os.ProductType -ne 1 -or [version]$os.Version -lt [version]'10.0.14393' -or ([version]$os.Version).Major -ne 10 -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64'){exit 31};
        DRIVER-DEFINITION
        function Device {
          @(Get-CimInstance Win32_PnPEntity | Where-Object {
            $_.Present -eq $true -and @($_.HardwareID | Where-Object {$_ -eq $family -or $_ -like ($family+'&*')}).Count -gt 0
          })
        };
        function Active($d) {
          $signed=@(Get-CimInstance Win32_PnPSignedDriver -Filter "DeviceClass='DISPLAY'" | Where-Object {$_.DeviceID -eq $d.PNPDeviceID -and $_.IsSigned -eq $true});
          return ($d.Service -eq $svc -and $d.ConfigManagerErrorCode -eq 0 -and $signed.Count -eq 1 -and [version]$signed[0].DriverVersion -ge $minimum);
        };
        $dev=@(Device); if($dev.Count -ne 1 -or $dev[0].HardwareID -notcontains $hw){exit 32};
        if(Active $dev[0]){exit (ActiveCode)};
        if(([int]$os.BuildNumber -lt $minBuild) -or ([int]$os.BuildNumber -gt $maxBuild)){exit 38};
        if($dev[0].Service -and $dev[0].Service -notin @('BasicDisplay','VgaSave')){exit 35};
        $found=@();
        foreach($cd in [IO.DriveInfo]::GetDrives()){
          if($cd.DriveType -ne [IO.DriveType]::CDRom -or !$cd.IsReady){continue};
          foreach($rel in $dirs){
            $p=Join-Path $cd.RootDirectory.FullName $rel;
            if(!(Test-Path -LiteralPath (Join-Path $p $inf) -PathType Leaf)){continue};
            $ok=$true; $dir=[IO.DirectoryInfo]$p;
            while($null -ne $dir){
              if($dir.Attributes -band [IO.FileAttributes]::ReparsePoint){$ok=$false};
              if($dir.FullName.TrimEnd([IO.Path]::DirectorySeparatorChar) -eq $cd.RootDirectory.FullName.TrimEnd([IO.Path]::DirectorySeparatorChar)){break};
              $dir=$dir.Parent
            };
            foreach($f in $digests.Keys){$file=Join-Path $p $f;
              if(!(Test-Path -LiteralPath $file -PathType Leaf)){$ok=$false;break};
              $info=Get-Item -LiteralPath $file;
              if(($info.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $info.Length -gt 200000 -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $digests[$f]){$ok=$false;break}
            };
            if(!$ok){exit 34};
            $sig=Get-AuthenticodeSignature -LiteralPath (Join-Path $p $cat);
            if($sig.Status -ne 'Valid' -or $null -eq $sig.SignerCertificate -or $sig.SignerCertificate.GetNameInfo([System.Security.Cryptography.X509Certificates.X509NameType]::SimpleName,$false) -ne 'Microsoft Windows Hardware Compatibility Publisher'){exit 34};
            $found+=,(Join-Path $p $inf)
          }
        };
        if($found.Count -ne 1){exit 33};
        """#
        code = code.replacingOccurrences(of: "TARGET-UUID", with: uuid.map { "[Guid]'\($0.uuidString)'" } ?? "$expectedLocalUUID")
            .replacingOccurrences(of: "DRIVER-DEFINITION", with: adapter.definition)
        if install {
            code += #"""

            $null=& (Join-Path ([Environment]::SystemDirectory) 'pnputil.exe') /add-driver $found[0] /install;
            $rc=$LASTEXITCODE;
            if($rc -eq 3010){exit 37}; if($rc -ne 0){exit 39};
            $after=@(Device); if($after.Count -eq 1 -and $after[0].HardwareID -contains $hw -and $after[0].PNPDeviceID -eq $dev[0].PNPDeviceID -and (Active $after[0])){exit (ActiveCode)};exit 36;
            """#
        } else {
            code += "exit $readyCode;"
        }
        code += "}catch{exit 39}"
        return code
    }
}

extension QXLGuestCheck {
    /// Fixed, independent maintenance operation. Sharing the read-only driver guard prevents
    /// the local exporter and PVE from disagreeing about hardware or the bound SMBIOS UUID.
    static func serviceScript(uuid: UUID?, install: Bool) -> String {
        let driver = fixedScript(uuid:uuid,install:false,adapter:.virtio)
            .replacingOccurrences(of:#"\bexit\b"#,with:"return",options:.regularExpression)
        var program = "$ErrorActionPreference='Stop';try {\nfunction ReadDriver {\n" + driver + "\n};\n" + #"""
        $state=ReadDriver; if($state -ne 44){exit $state};
        $os=Get-CimInstance Win32_OperatingSystem;
        if([int]$os.BuildNumber -lt 22000 -or [int]$os.BuildNumber -gt 26200 -or ![Environment]::Is64BitProcess){exit 38};
        $cpu=@(Get-CimInstance Win32_Processor);
        if(!$cpu.Count -or @($cpu | Where-Object { $_.Architecture -ne 9 -or $_.AddressWidth -ne 64 }).Count){exit 38};
        $dev=@(Get-CimInstance Win32_PnPEntity | Where-Object { $_.Present -and $_.HardwareID -contains 'PCI\VEN_1AF4&DEV_1050&SUBSYS_11001AF4&REV_01' });
        $signed=@(Get-CimInstance Win32_PnPSignedDriver -Filter "DeviceClass='DISPLAY'" | Where-Object { $_.DeviceID -eq $dev[0].PNPDeviceID -and $_.IsSigned -eq $true });
        if($dev.Count -ne 1 -or $signed.Count -ne 1 -or $signed[0].DriverVersion -ne '100.103.104.30200'){exit 38};
        $admin=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent());
        if(!$admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){exit 53};
        $product='{61CCDE52-1332-4922-8DBB-4E37FDF3FCB8}';
        $feature='FE_viogpudo_service';$parent='FE_viogpudo_driver';
        $pin='4f4388468a7ac5286bd1f1924ef02e7281a60a600390a7cfcfd55809efc0889f';
        $media=@(foreach($cd in [IO.DriveInfo]::GetDrives()){
          if($cd.DriveType -ne [IO.DriveType]::CDRom -or !$cd.IsReady){continue};
          $path=Join-Path $cd.RootDirectory.FullName 'virtio-win-gt-x64.msi';
          if(Test-Path -LiteralPath $path -PathType Leaf){
            $item=Get-Item -LiteralPath $path;
            if(($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.Length -gt 512MB -or $path -notmatch '^[A-Za-z]:\\virtio-win-gt-x64\.msi$'){exit 34};
            $path
          }
        });
        if($media.Count -ne 1){exit 33};
        $path=$media[0];
        $lock=[IO.File]::Open($path,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read);
        try {
          if((Get-FileHash -InputStream $lock -Algorithm SHA256).Hash -ne $pin){exit 34};
          $installer=New-Object -ComObject WindowsInstaller.Installer;
          function MsiProperty($obj,$name,[object[]]$arguments) {
            $flags=[Reflection.BindingFlags]::GetProperty;
            $value=$obj.GetType().InvokeMember($name,$flags,$null,$obj,$arguments);
            if($name -in 'Features','ProductsEx','PatchesEx'){
              if($null -eq $value){throw 'missing MSI collection'};
              $count=[int]$value.GetType().InvokeMember('Count',$flags,$null,$value,@());
              if($count -lt 0 -or $count -gt 2048){throw 'invalid MSI collection length'};
              for($i=0;$i -lt $count;$i++){
                $value.GetType().InvokeMember('Item',$flags,$null,$value,@([int]$i))
              }
            } else { $value }
          }
          function Features {
            $states=@{};
            foreach($id in (MsiProperty $installer 'Features' @($product))){
              if($states.ContainsKey($id)){throw 'duplicate feature'};
              $s=[int](MsiProperty $installer 'FeatureState' @($product,[string]$id));
              if($s -notin 1,2,3,4){throw 'unknown feature state'};$states[$id]=$s
            };
            return $states
          };
          $installed=@(MsiProperty $installer 'ProductsEx' @($product,'S-1-1-0',7));
          if($installed.Count -ne 1 -or (MsiProperty $installed[0] 'Context' @()) -ne 4 -or (MsiProperty $installed[0] 'State' @()) -ne 5){exit 52};
          $record=$installed[0];
          if((MsiProperty $record 'InstallProperty' @('VersionString')) -cne '0.1.302' -or (MsiProperty $record 'InstallProperty' @('Transforms'))){exit 52};
          if(@(MsiProperty $installer 'PatchesEx' @($product,'',4,15)).Count -ne 0){exit 52};
          $package='{8D9321CF-DF3E-46A5-BEFC-FEBA73A477AC}';
          if((MsiProperty $record 'InstallProperty' @('PackageCode')) -ne $package){exit 52};
          $before=Features;
          if($before[$parent] -ne 3 -or $before[$feature] -ne 2){exit 54};
        """#
        if install {
            program += #"""

              $exe=Join-Path ([Environment]::SystemDirectory) 'msiexec.exe';
              $process=Start-Process -FilePath $exe -ArgumentList @('/i',$path,'ADDLOCAL=FE_viogpudo_service','/qn','/norestart','REBOOT=ReallySuppress') -Wait -PassThru;
              if($process.ExitCode -eq 3010){exit 37};if($process.ExitCode -ne 0){exit 39};
              $after=Features;
              if($after.Count -ne $before.Count -or $after[$feature] -ne 3){exit 54};
              foreach($id in $before.Keys){if($id -cne $feature -and (!$after.ContainsKey($id) -or $after[$id] -ne $before[$id])){exit 54}};
              if((ReadDriver) -ne 42){exit 54};exit 55;
            """#
        } else { program += "\nexit 51;" }
        return program + "\n}finally{$lock.Dispose()}\n}catch{exit 39}"
    }
}

