# Hosted Windows test only. Download the official pinned MSI; open its database read-only.
# Never install the MSI, invoke a custom action, change policies or query a real guest.
param([Parameter(Mandatory)][string]$KitScript,[Parameter(Mandatory)][string]$Scratch,[string]$MediaPath)
$ErrorActionPreference='Stop'
$pin='4f4388468a7ac5286bd1f1924ef02e7281a60a600390a7cfcfd55809efc0889f'
$url='https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/archive-virtio/virtio-win-0.1.302-1/virtio-win-gt-x64.msi'
# Native, network-independent SDK check on a disposable hosted runner. Reads one existing
# per-machine product's registration; doesn't log the product name, modify it or run an installer.
$msi=New-Object -ComObject WindowsInstaller.Installer
function MsiProperty($obj,$name,[object[]]$arguments) {
  try { $obj.GetType().InvokeMember($name,[Reflection.BindingFlags]::GetProperty,$null,$obj,$arguments) }
  catch { throw ("Windows Installer read-only call "+$name+" failed: "+$_.Exception.Message) }
}
$uninstall='HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
$code=Get-ItemProperty $uninstall | Where-Object { $_.WindowsInstaller -eq 1 -and $_.PSChildName -match '^\{[A-Fa-f0-9-]{36}\}
$null=MsiProperty $entry 'InstallProperty' @('VersionString')
$null=MsiProperty $entry 'InstallProperty' @('PackageCode')
$null=MsiProperty $entry 'InstallProperty' @('Transforms')
$null=@(MsiProperty $msi 'PatchesEx' @([string]$entry.ProductCode,'',4,15))
$ids=@(MsiProperty $msi 'Features' @([string]$entry.ProductCode))
if(!$ids.Count){throw 'Cannot enumerate published features of known installed product'}
$null=MsiProperty $msi 'FeatureState' @([string]$entry.ProductCode,[string]$ids[0])
$unknown='{748F37D7-F14D-49F1-8D7B-C42090A5C59C}'
if(@(MsiProperty $msi 'ProductsEx' @($unknown,'S-1-1-0',7)).Count -ne 0){throw 'Unexpected synthetic product'}
Write-Output 'MRV_WINDOWS_INSTALLER_REGISTRATION_READ_ONLY_OK'
$product='{61CCDE52-1332-4922-8DBB-4E37FDF3FCB8}'
$package='{8D9321CF-DF3E-46A5-BEFC-FEBA73A477AC}'
$text=Get-Content -LiteralPath $KitScript -Raw
if(!$text.Contains($pin) -or !$text.Contains($package) -or !$text.Contains($product)){throw 'Kit metadata mismatch'}
if($MediaPath){
  $file=(Resolve-Path -LiteralPath $MediaPath).Path
} else {
  $file=Join-Path $Scratch 'official-viogpu-readonly.msi'
  Invoke-WebRequest -UseBasicParsing -Uri $url -MaximumRedirection 0 -TimeoutSec 35 -OutFile $file
}
$actual=(Get-FileHash $file -Algorithm SHA256).Hash
if($actual -ne $pin){
  $stream=[IO.File]::OpenRead($file)
  try {
    $header=New-Object byte[] 8
    $n=$stream.Read($header,0,$header.Length)
    $magic=[BitConverter]::ToString($header,0,$n)
    # Hosted runners sometimes get a small HTML page, not any MSI. Do not try to
    # evade this, parse the HTML, or treat it as media. Explicit offline checks stay strict.
    if(!$MediaPath -and $env:GITHUB_ACTIONS -eq 'true' -and $stream.Length -lt 131072 -and $magic -eq '3C-21-64-6F-63-74-79-70'){
      $message='Fedora returned an HTML page to the hosted runner. Official MSI media metadata check NOT RUN. Native Windows Installer read-only checks passed; this is not guest installation acceptance.'
      Write-Output ('::warning::'+$message)
      Add-Content -LiteralPath $env:GITHUB_STEP_SUMMARY -Value $message
      return
    }
    throw "Official MSI refused: received $($stream.Length) bytes; header=$magic SHA256=$actual. No MSI database opened."
  } finally { $stream.Dispose() }
}
$db=$msi.OpenDatabase($file,0)
function Column([string]$sql){
  $view=$db.OpenView($sql)
  try {
    $view.Execute()
    while($r=$view.Fetch()){ $r.StringData(1) }
  } finally { $view.Close() }
}
if((Column 'SELECT `Value` FROM `Property` WHERE `Property`=''ProductCode''') -ne $product -or
   (Column 'SELECT `Value` FROM `Property` WHERE `Property`=''ProductVersion''') -ne '0.1.302' -or
   (Column 'SELECT `Feature_Parent` FROM `Feature` WHERE `Feature`=''FE_viogpudo_service''') -cne 'FE_viogpudo_driver'){ throw 'MSI metadata mismatch' }
$summary=$msi.GetType().InvokeMember('SummaryInformation','GetProperty',$null,$msi,@($file,0))
if($summary.GetType().InvokeMember('Property','GetProperty',$null,$summary,@(9)) -ne $package){throw 'Package identity mismatch'}
$cabs=@(Column 'SELECT `Cabinet` FROM `Media`')
if(!$cabs.Count -or @($cabs | Where-Object {$_ -notlike '#*'}).Count){ throw 'External cabinet is not supported' }
Write-Output 'MRV_VERIFIED_OFFICIAL_MSI_READ_ONLY'
 } |
  ForEach-Object { [string]$_.PSChildName } | Where-Object { (MsiProperty $msi 'ProductState' @([string]$_)) -eq 5 } | Select-Object -First 1
if(!$code){throw 'No registered machine MSI in hosted runner registry for the read-only fixture'}
$registered=@(MsiProperty $msi 'ProductsEx' @([string]$code,'S-1-1-0',7))
$entry=$registered | Where-Object { $_.Context -eq 4 -and $_.State -eq 5 } | Select-Object -First 1
if(!$entry){throw ("Known installed product lookup returned "+$registered.Count+" items; contexts="+($registered.Context -join ',')+" states="+($registered.State -join ','))}
$null=MsiProperty $entry 'InstallProperty' @('VersionString')
$null=MsiProperty $entry 'InstallProperty' @('PackageCode')
$null=MsiProperty $entry 'InstallProperty' @('Transforms')
$null=@(MsiProperty $msi 'PatchesEx' @([string]$entry.ProductCode,'',4,15))
$ids=@(MsiProperty $msi 'Features' @([string]$entry.ProductCode))
if(!$ids.Count){throw 'Cannot enumerate published features of known installed product'}
$null=MsiProperty $msi 'FeatureState' @([string]$entry.ProductCode,[string]$ids[0])
$unknown='{748F37D7-F14D-49F1-8D7B-C42090A5C59C}'
if(@(MsiProperty $msi 'ProductsEx' @($unknown,'S-1-1-0',7)).Count -ne 0){throw 'Unexpected synthetic product'}
Write-Output 'MRV_WINDOWS_INSTALLER_REGISTRATION_READ_ONLY_OK'
$product='{61CCDE52-1332-4922-8DBB-4E37FDF3FCB8}'
$package='{8D9321CF-DF3E-46A5-BEFC-FEBA73A477AC}'
$text=Get-Content -LiteralPath $KitScript -Raw
if(!$text.Contains($pin) -or !$text.Contains($package) -or !$text.Contains($product)){throw 'Kit metadata mismatch'}
if($MediaPath){
  $file=(Resolve-Path -LiteralPath $MediaPath).Path
} else {
  $file=Join-Path $Scratch 'official-viogpu-readonly.msi'
  Invoke-WebRequest -UseBasicParsing -Uri $url -MaximumRedirection 0 -TimeoutSec 35 -OutFile $file
}
$actual=(Get-FileHash $file -Algorithm SHA256).Hash
if($actual -ne $pin){
  $stream=[IO.File]::OpenRead($file)
  try {
    $header=New-Object byte[] 8
    $n=$stream.Read($header,0,$header.Length)
    $magic=[BitConverter]::ToString($header,0,$n)
    # Hosted runners sometimes get a small HTML page, not any MSI. Do not try to
    # evade this, parse the HTML, or treat it as media. Explicit offline checks stay strict.
    if(!$MediaPath -and $env:GITHUB_ACTIONS -eq 'true' -and $stream.Length -lt 131072 -and $magic -eq '3C-21-64-6F-63-74-79-70'){
      $message='Fedora returned an HTML page to the hosted runner. Official MSI media metadata check NOT RUN. Native Windows Installer read-only checks passed; this is not guest installation acceptance.'
      Write-Output ('::warning::'+$message)
      Add-Content -LiteralPath $env:GITHUB_STEP_SUMMARY -Value $message
      return
    }
    throw "Official MSI refused: received $($stream.Length) bytes; header=$magic SHA256=$actual. No MSI database opened."
  } finally { $stream.Dispose() }
}
$db=$msi.OpenDatabase($file,0)
function Column([string]$sql){
  $view=$db.OpenView($sql)
  try {
    $view.Execute()
    while($r=$view.Fetch()){ $r.StringData(1) }
  } finally { $view.Close() }
}
if((Column 'SELECT `Value` FROM `Property` WHERE `Property`=''ProductCode''') -ne $product -or
   (Column 'SELECT `Value` FROM `Property` WHERE `Property`=''ProductVersion''') -ne '0.1.302' -or
   (Column 'SELECT `Feature_Parent` FROM `Feature` WHERE `Feature`=''FE_viogpudo_service''') -cne 'FE_viogpudo_driver'){ throw 'MSI metadata mismatch' }
$summary=$msi.GetType().InvokeMember('SummaryInformation','GetProperty',$null,$msi,@($file,0))
if($summary.GetType().InvokeMember('Property','GetProperty',$null,$summary,@(9)) -ne $package){throw 'Package identity mismatch'}
$cabs=@(Column 'SELECT `Cabinet` FROM `Media`')
if(!$cabs.Count -or @($cabs | Where-Object {$_ -notlike '#*'}).Count){ throw 'External cabinet is not supported' }
Write-Output 'MRV_VERIFIED_OFFICIAL_MSI_READ_ONLY'
