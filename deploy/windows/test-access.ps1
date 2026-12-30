#Requires -Version 5.1
$ErrorActionPreference = 'Stop'
Import-Module "$PSScriptRoot/BeeBox.Common.psm1" -Force
. "$PSScriptRoot/BeeBox.Access.ps1"

function Check($Condition, $Message) {
    if (-not $Condition) { throw $Message }
}
function Reject([scriptblock]$Action) {
    try { $null = & $Action } catch { return }
    throw "Unexpected acceptance of $Action"
}

$legacy = '-m backend.server --host 0.0.0.0 --port 18181'
$old = Resolve-BeeBoxListener $legacy @{}
Check ($old.Arguments -ceq $legacy) 'Old arguments must default to token'
$local = Resolve-BeeBoxListener $legacy @{AccessMode='local'}
Check ($local.Arguments -ceq '-m backend.server --host 127.0.0.1 --port 18181 --access-mode local') 'Local only'
$remote = Resolve-BeeBoxListener $legacy @{AccessMode='trusted-network';TrustedSource='192.0.2.7'}
Check ($remote.Arguments -ceq "$legacy --access-mode trusted-network --trusted-source 192.0.2.7") 'Explicit trusted source'
Check ((Resolve-BeeBoxListener $remote.Arguments @{}).Arguments -ceq $remote.Arguments) 'Upgrade retains policy'
Check ((Resolve-BeeBoxListener $remote.Arguments @{AccessMode='token'}).Arguments -ceq $legacy) 'Rollback supports old server'
Reject { Resolve-BeeBoxListener $legacy @{AccessMode='local';BindAddress='0.0.0.0'} }
Reject { Resolve-BeeBoxListener $remote.Arguments @{AccessMode='trusted-network'} }
Reject { Resolve-BeeBoxListener $legacy @{TrustedSource='192.0.2.7'} }
foreach ($bad in '127.0.0.1', 'fe80::1%1', '::', '0.0.0.0', '192.0.2.7/24', 'ff02::1', '1.2.3', '127.0.0.2', '192.0.2.07', '::ffff:127.0.0.1') {
    Reject { Resolve-BeeBoxListener $legacy @{AccessMode='trusted-network';TrustedSource=$bad} }
}
Reject { Resolve-BeeBoxListener $remote.Arguments @{BindAddress='192.0.2.2'} }
Reject { Resolve-BeeBoxListener $remote.Arguments @{Port=11111} }
$trusted = @{ AccessMode='trusted-network'; TrustedSource='192.0.2.7' }
Reject { Resolve-BeeBoxListener $local.Arguments $trusted }
$trusted.BindAddress = '::'
Reject { Resolve-BeeBoxListener $local.Arguments $trusted }
$trusted.TrustedSource = '2001:db8::7'
$ipv6 = Resolve-BeeBoxListener $local.Arguments $trusted
Check ($ipv6.BaseUrl -ceq 'http://[::1]:18181') 'IPv6 network listener'
foreach ($bad in '2001:db8::192.0.2.07', '2001:db8::192.0.7', '2001:db8:::7', '::ffff:192.0.2.7', '0:0:0:0:0:0:0:1') {
    Reject { Resolve-BeeBoxListener $legacy @{AccessMode='trusted-network';BindAddress='::';TrustedSource=$bad} }
    Reject { Resolve-BeeBoxListener $legacy @{AccessMode='trusted-network';BindAddress=$bad;TrustedSource='2001:db8::7'} }
}
$mixed = Resolve-BeeBoxListener $ipv6.Arguments @{AccessMode='trusted-network';TrustedSource='2001:db8::192.0.2.7'}
Check ($mixed.Arguments.EndsWith(' --trusted-source 2001:db8::192.0.2.7')) 'Canonical IPv4 suffix'
foreach ($wildcard in '0:0:0:0:0:0:0:0', '0::0', '::0.0.0.0') {
    $upgrade = Resolve-BeeBoxListener $ipv6.Arguments.Replace('host :: ', "host $wildcard ") @{}
    Check ($upgrade.BaseUrl -ceq 'http://[::1]:18181') 'Equivalent IPv6 wildcard on upgrade'
    Reject { Resolve-BeeBoxListener $legacy @{AccessMode='trusted-network';BindAddress='::';TrustedSource=$wildcard} }
}
foreach ($bad in '127.1', '::1%1', '[::1]', '::ffff:127.0.0.1') {
    Reject { Resolve-BeeBoxListener $legacy @{AccessMode='local';BindAddress=$bad} }
}
Write-Output 'Listener checks passed'

$root = Join-Path ([IO.Path]::GetTempPath()) ("beebox-access-" + [guid]::NewGuid())
$folder = New-Item -Path "$root/secrets/winsw" -ItemType Directory -Force
$xml = Join-Path $folder.FullName 'BeeBoxService.xml'
$file = "$root/secrets/settings.env"
$original = @(
    '# synthetic test'
    "BEEBOX_API_TOKEN=$(New-BeeBoxToken)"
    'BEEBOX_DATA_DIR="custom data"'
    'OTHER="  ''quoted''  "'
) -join [Environment]::NewLine
[IO.File]::WriteAllText($file, $original)
[IO.File]::WriteAllText($xml, "<service><id>BeeBox</id><arguments>$($remote.Arguments)</arguments></service>")
$plan = Get-BeeBoxInstallPlan $file $xml @{}
Check ($plan.Listener.Mode -eq 'trusted-network') 'WinSW upgrade'
Check ($plan.Settings.OTHER -ceq "  'quoted'  ") 'Retain quoted settings'
$plan.Settings.BEEBOX_GIT_COMMIT = 'synthetic'
Save-BeeBoxSettings $plan
Check ([IO.File]::ReadAllText($file).StartsWith($original)) 'Retain existing text'
$plan = Get-BeeBoxInstallPlan $file $xml @{}
[IO.File]::AppendAllText($file, '# rotated')
Reject { Save-BeeBoxSettings $plan }
Check ([IO.File]::ReadAllText($file).EndsWith('# rotated')) 'Concurrent changes retained'
foreach ($bad in ([char]0xfeff + $original), ($original + [char]0x2028), ($original + [Environment]::NewLine + 'other=duplicate')) {
    [IO.File]::WriteAllText($file, $bad)
    Reject { Get-BeeBoxInstallPlan $file $xml @{} }
}
Write-Output 'Settings checks passed'

[IO.File]::WriteAllText($file, $original)
function Preview($Script, $Options, $Expected) {
    $output = & powershell -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot/$Script.ps1" -Root $root -DryRun @Options
    $text = $output -join [Environment]::NewLine
    Check ($LASTEXITCODE -eq 0 -and $text.Contains("Business access: $Expected")) "Unexpected $Script preview"
    Check (-not $text.Contains($plan.Settings.BEEBOX_API_TOKEN)) 'No credential in preview'
    Check ([IO.File]::ReadAllText($file).Equals($original)) 'No changes on preview'
}
Preview install @() 'trusted-network'
Preview install @('-AccessMode', 'token') 'token'
Preview install @('-AccessMode', 'local') 'local'
Preview deploy @('-Tag', 'v0.0.0-dry-run') 'trusted-network'
function RejectListener($Script, $Options) {
    $ErrorActionPreference = 'Continue'
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot/$Script.ps1" -Root $root -DryRun @Options 2>&1
    Check ($LASTEXITCODE -ne 0 -and $out -match 'non-loopback') "Expected $Script listener rejection"
    Check ([IO.File]::ReadAllText($file).Equals($original)) 'Rejected preview retained settings'
}
$definition = [IO.File]::ReadAllText($xml)
[IO.File]::WriteAllText($xml, $definition.Replace($remote.Arguments, $local.Arguments))
RejectListener install @('-AccessMode', 'trusted-network', '-TrustedSource', '192.0.2.7')
[IO.File]::WriteAllText($xml, $definition.Replace('0.0.0.0', '::'))
RejectListener deploy @('-Tag', 'v0.0.0-dry-run')
[IO.File]::WriteAllText($xml, $definition)
Write-Output 'Upgrade previews passed'

# A directory raises UnauthorizedAccessException on file reads without ACL edits.
foreach ($path in $file, $xml) {
    Move-Item $path "$path.saved"
    $null = New-Item -ItemType Directory -Path $path
    try {
        Reject { Get-BeeBoxInstallPlan $file $xml @{} }
        $preview = Get-BeeBoxInstallPlan $file $xml @{} -DryRun
        Reject { Save-BeeBoxSettings $preview }
        foreach ($script in 'install','deploy') {
            $out = & powershell -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot/$script.ps1" -Root $root -DryRun -Tag v0.0.0-dry-run
            Check ($LASTEXITCODE -eq 0 -and $out -match 'Business access: unverified') "Restricted $script preview"
        }
    }
    finally {
        Remove-Item $path
        Move-Item "$path.saved" $path
    }
}
Write-Output 'Restricted previews passed'

# Supply synthetic OS inventory only. No real network or service queries.
function Get-NetIPAddress { return [pscustomobject]@{IPAddress='192.0.2.13'} }
function Get-NetTCPConnection {
    param($LocalAddress, $LocalPort, $RemoteAddress, $RemotePort, $State)
    Check ($LocalPort -eq 18181 -and $RemotePort -eq 4321 -and $State -eq 'Established') 'Check the connected socket'
    return [pscustomobject]@{OwningProcess=7}
}
function Get-CimInstance {
    param($ClassName, $Filter, $Property)
    if ($ClassName -eq 'Win32_Service') {
        return [pscustomobject]@{Name='BeeBox';ProcessId=3;State='Running'}
    }
    if ($Filter -eq 'ProcessId=7') {
        return [pscustomobject]@{CreationDate=[datetime]'2020-01-02';ParentProcessId=3}
    }
    return [pscustomobject]@{CreationDate=[datetime]'2020-01-01';ExecutablePath='synthetic.exe'}
}
Assert-BeeBoxBind '192.0.2.13'
Reject { Assert-BeeBoxBind '192.0.2.14' }
$service = [Net.IPEndPoint]::new([Net.IPAddress]::Loopback, 18181)
$peer = [Net.IPEndPoint]::new([Net.IPAddress]::Loopback, 4321)
Assert-BeeBoxConnection $service $peer BeeBox synthetic.exe
Reject { Assert-BeeBoxConnection $service $peer BeeBox other.exe }
Reject { Assert-BeeBoxConnection $service $peer Other synthetic.exe }
Write-Output 'Connection ownership checks passed'

# Round-trip actual WinSW template and deployment commit update.
$empty = Get-BeeBoxInstallPlan "$root/new-settings" "$root/new-service" @{}
Check ($empty.Listener.Mode -eq 'token') 'First installation'
$empty.Settings.BEEBOX_API_TOKEN = New-BeeBoxToken
Save-BeeBoxSettings $empty
$spec = @{
    TemplatePath = "$PSScriptRoot/BeeBoxService.xml.template"
    Destination = $empty.Xml
    PythonPath = 'python.exe'
    SettingsValues = $empty.Settings
    Arguments = $remote.Arguments
    WorkingDirectory = $root
    LogDirectory = $root
    ServiceId = 'BeeBox'
    DisplayName = 'BeeBox'
}
Write-BeeBoxServiceXml @spec
$upgrade = Get-BeeBoxInstallPlan $empty.File $empty.Xml @{}
$upgrade.Settings.BEEBOX_GIT_COMMIT = 'synthetic'
Save-BeeBoxSettings $upgrade
Set-ServiceCommitEnv -Plan $upgrade -Commit synthetic
$after = Get-BeeBoxInstallPlan $empty.File $empty.Xml @{}
Check ($after.Listener.Arguments -ceq $remote.Arguments) 'Deployment preserves WinSW arguments'
Check ($after.Settings.BEEBOX_API_TOKEN -ceq $empty.Settings.BEEBOX_API_TOKEN) 'Operator retained'
$rollback = Get-BeeBoxInstallPlan $empty.File $empty.Xml @{AccessMode='token'}
$spec.Arguments = $rollback.Listener.Arguments
Write-BeeBoxServiceXml @spec
Check ((Get-BeeBoxInstallPlan $empty.File $empty.Xml @{}).Listener.Arguments -ceq $legacy) 'Rollback removes policy'
Reject { Set-ServiceCommitEnv -Plan $after -Commit stale }
Write-Output 'WinSW and deployment round trip passed'
