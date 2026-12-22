# Hosted Windows test only. Download the official pinned MSI; open its database read-only.
# Never install the MSI, invoke a custom action, change policies or query a real guest.
param([Parameter(Mandatory)][string]$KitScript,[Parameter(Mandatory)][string]$Scratch)
$ErrorActionPreference='Stop'
$pin='4f4388468a7ac5286bd1f1924ef02e7281a60a600390a7cfcfd55809efc0889f'
$url='https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/archive-virtio/virtio-win-0.1.302-1/virtio-win-gt-x64.msi'
$file=Join-Path $Scratch 'official-viogpu-readonly.msi'
Invoke-WebRequest -UseBasicParsing -Uri $url -MaximumRedirection 0 -OutFile $file
$actual=(Get-FileHash $file -Algorithm SHA256).Hash
if($actual -ne $pin){
  $stream=[IO.File]::OpenRead($file)
  try {
    $header=New-Object byte[] 8
    $n=$stream.Read($header,0,$header.Length)
    $magic=[BitConverter]::ToString($header,0,$n)
    throw "Official MSI refused: received $($stream.Length) bytes; header=$magic SHA256=$actual. No MSI database opened."
  } finally { $stream.Dispose() }
}
$msi=New-Object -ComObject WindowsInstaller.Installer
$db=$msi.OpenDatabase($file,0)
function Column([string]$sql){
  $view=$db.OpenView($sql)
  try {
    $view.Execute()
    while($r=$view.Fetch()){ $r.StringData(1) }
  } finally { $view.Close() }
}
$product='{61CCDE52-1332-4922-8DBB-4E37FDF3FCB8}'
$package='{8D9321CF-DF3E-46A5-BEFC-FEBA73A477AC}'
if((Column 'SELECT `Value` FROM `Property` WHERE `Property`=''ProductCode''') -ne $product -or
   (Column 'SELECT `Value` FROM `Property` WHERE `Property`=''ProductVersion''') -ne '0.1.302' -or
   (Column 'SELECT `Feature_Parent` FROM `Feature` WHERE `Feature`=''FE_viogpudo_service''') -cne 'FE_viogpudo_driver'){ throw 'MSI metadata mismatch' }
$summary=$msi.GetType().InvokeMember('SummaryInformation','GetProperty',$null,$msi,@($file,0))
if($summary.GetType().InvokeMember('Property','GetProperty',$null,$summary,@(9)) -ne $package){throw 'Package identity mismatch'}
$cabs=@(Column 'SELECT `Cabinet` FROM `Media`')
if(!$cabs.Count -or @($cabs | Where-Object {$_ -notlike '#*'}).Count){ throw 'External cabinet is not supported' }
# Test actual Windows PowerShell 5.1 COM binder for the enumeration used by preflight.
$unknown='{748F37D7-F14D-49F1-8D7B-C42090A5C59C}'
function MsiProperty($obj,$name,[object[]]$arguments) {
  $obj.GetType().InvokeMember($name,[Reflection.BindingFlags]::GetProperty,$null,$obj,$arguments)
}
if(@(MsiProperty $msi 'ProductsEx' @($unknown,'S-1-1-0',7)).Count -ne 0 -or
   @(MsiProperty $msi 'PatchesEx' @($unknown,$null,4,15)).Count -ne 0){throw 'Unexpected synthetic product'}
$text=Get-Content -LiteralPath $KitScript -Raw
if(!$text.Contains($pin) -or !$text.Contains($package) -or !$text.Contains($product)){throw 'Kit is not bound to the inspected official MSI'}
Write-Output 'MRV_VERIFIED_OFFICIAL_MSI_READ_ONLY'
