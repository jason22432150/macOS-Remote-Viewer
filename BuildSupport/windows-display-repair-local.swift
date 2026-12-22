import Foundation

@main
struct WindowsGuestRepairExporter {
    static func main() {
        func body(_ adapter: QXLAdapter, _ install: Bool) -> String {
            // Only transform the reviewed fixed template; make it a local function.
            QXLGuestCheck.fixedScript(uuid: nil, install: install, adapter: adapter)
                .replacingOccurrences(of: #"\bexit\b"#, with: "return", options: .regularExpression)
        }
        print(#"""
        param([switch]$Install)
        $ErrorActionPreference = 'Stop'
        $ProgressPreference = 'SilentlyContinue'
        """#)
        for (name, adapter, install) in [
            ("CheckQxl", QXLAdapter.qxl, false), ("InstallQxl", .qxl, true),
            ("CheckVirtio", .virtio, false), ("InstallVirtio", .virtio, true)
        ] {
            print("function \(name) {\n\(body(adapter, install))\n}")
        }
        print(#"""
        try {
          $expectedLocalUUID = [Guid](Get-CimInstance Win32_ComputerSystemProduct).UUID
          if($expectedLocalUUID -eq [Guid]::Empty -or $expectedLocalUUID.ToString() -eq 'ffffffff-ffff-ffff-ffff-ffffffffffff'){
            Write-Output 'Cannot verify this local Windows device.'; exit 1
          }
          $gpu = @(Get-CimInstance Win32_PnPEntity | Where-Object {
            $_.Present -eq $true -and @($_.HardwareID | Where-Object {
                $_ -like 'PCI\VEN_1B36&DEV_0100*' -or $_ -like 'PCI\VEN_1AF4&DEV_1050*'
            }).Count -gt 0
          })
          if($gpu.Count -ne 1){Write-Output 'Exactly one supported QXL or VirtIO GPU must be present.';exit 1}
          $qxl = @($gpu[0].HardwareID | Where-Object {$_ -eq 'PCI\VEN_1B36&DEV_0100&SUBSYS_11001AF4'}).Count -eq 1
          $virt = @($gpu[0].HardwareID | Where-Object {$_ -eq 'PCI\VEN_1AF4&DEV_1050&SUBSYS_11001AF4&REV_01'}).Count -eq 1
          if($qxl -eq $virt){Write-Output 'Cannot verify an unambiguous hardware ID.';exit 1}
          $driver = if($qxl){'QXL 0.21, Windows 10 x64'}else{'VirtIO GPU DOD 0.1.302-1, Windows 11 x64'}
          $result = if($qxl){CheckQxl}else{CheckVirtio}
          Write-Output ('Local driver: '+$driver)
          if($result -in 22,42,43,44,45){
             Write-Output ('Compatible signed driver already active (status '+$result+'). Actual resolution not verified.');exit 0
          }
          if($result -notin 21,41){
             Write-Output ('Preflight refused (status '+$result+'). No changes. See README.md.');exit 1
          }
          if(!$Install){Write-Output 'Check only; matching device and signed official media verified, nothing installed.';exit 0}
          $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
          $admin = New-Object Security.Principal.WindowsPrincipal($identity)
          if(!$admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){
             Write-Output 'Refused. Use a local Administrator PowerShell.';exit 1
          }
          $answer = Read-Host 'Apply only this listed driver to the current guest without restarting? Type INSTALL to confirm'
          if($answer -cne 'INSTALL'){Write-Output 'Cancelled. No changes.';exit 0}
          $result = if($qxl){InstallQxl}else{InstallVirtio}
          if($result -in 22,42,43,44,45){
             Write-Output ('Compatible signed driver active (status '+$result+'). Test the actual guest resolution.');exit 0
          }
          if($result -eq 37){Write-Output 'Windows asks for a restart; not restarted.';exit 2}
          if($result -eq 36){Write-Output 'Package was accepted, but device activation is not verified.';exit 2}
          Write-Output ('Activation not verified (status '+$result+'). Do not force or automatically retry.');exit 1
        } catch { Write-Output 'Could not verify this Windows guest or installation. No automatic retry.';exit 1 }
        """#)
    }
}
