# The service arguments are the only source of business access policy.
function ConvertTo-BeeBoxAddress([string]$Address) {
    $ip = $null
    if ($Address -cnotmatch '^[0-9A-Fa-f:.]+\z' -or -not [Net.IPAddress]::TryParse($Address, [ref]$ip)) {
        throw 'Expected an IP address.'
    }
    $octets = $ip.GetAddressBytes()
    if ($octets.Count -eq 4) {
        if ($ip.ToString() -cne $Address -or $octets[0] -ge 224 -or
            ($octets[0] -eq 0 -and $Address -ne '0.0.0.0') -or
            ($octets[0] -eq 169 -and $octets[1] -eq 254)) {
            throw 'Invalid IPv4 address.'
        }
    }
    elseif ($ip.IsIPv4MappedToIPv6 -or $ip.IsIPv6Multicast -or $ip.IsIPv6LinkLocal) {
        throw 'Invalid IPv6 address.'
    }
    # .NET also accepts leading zeros in an IPv6 address's dotted IPv4 suffix.
    elseif ($Address.Contains('.') -and $ip.MapToIPv4().ToString() -cne $Address.Split(':')[-1]) {
        throw 'Invalid IPv4 suffix.'
    }
    return $ip
}

function Resolve-BeeBoxListener([string]$Previous, $Options) {
    $pattern = '^-m backend\.server --host (\S+) --port (\d+)(?: --access-mode (\S+)(?: --trusted-source (\S+))?)?\z'
    if ($Previous -cnotmatch $pattern) { throw 'Unexpected WinSW arguments. Verify the installed service definition.' }
    $bind = $Matches[1]
    $number = [int]$Matches[2]
    $mode = $Matches[3]
    $source = $Matches[4]
    if (-not $mode) { $mode = 'token' }

    if ($Options.ContainsKey('AccessMode')) {
        $mode = $Options.AccessMode
        $source = $Options.TrustedSource
        if ($mode -eq 'local' -and -not $Options.ContainsKey('BindAddress')) { $bind = '127.0.0.1' }
    }
    elseif ($Options.ContainsKey('TrustedSource')) { throw 'Specify -AccessMode trusted-network explicitly.' }
    if ($mode -ceq 'trusted-network' -and -not $Options.ContainsKey('AccessMode') -and (
        ($Options.ContainsKey('BindAddress') -and $bind -ne $Options.BindAddress) -or
        ($Options.ContainsKey('Port') -and $number -ne $Options.Port)
    )) {
        throw 'Reconfirm access mode and trusted source when changing the listener.'
    }
    if ($Options.ContainsKey('BindAddress')) { $bind = $Options.BindAddress }
    if ($Options.ContainsKey('Port')) { $number = $Options.Port }
    if ($number -lt 1 -or $number -gt 65535) { throw 'Invalid service port.' }
    if ($bind -eq 'localhost') { $bind = '127.0.0.1' }
    $address = ConvertTo-BeeBoxAddress $bind
    $arguments = "-m backend.server --host $bind --port $number"
    if ($mode -ceq 'trusted-network') {
        $peer = ConvertTo-BeeBoxAddress $source
        if ([Net.IPAddress]::IsLoopback($peer) -or $peer.ToString() -in '0.0.0.0','::') {
            throw 'Specify a remote unicast IP address.'
        }
        if ([Net.IPAddress]::IsLoopback($address) -or $address.AddressFamily -ne $peer.AddressFamily) {
            throw 'Specify a non-loopback -BindAddress in the same IP family as the trusted source.'
        }
        $arguments += " --access-mode trusted-network --trusted-source $source"
    }
    elseif ($null -ne $source) { throw 'Only trusted-network accepts a trusted source.' }
    elseif ($mode -ceq 'local') {
        if (-not [Net.IPAddress]::IsLoopback($address)) { throw 'Local requires a loopback listener.' }
        $arguments += ' --access-mode local'
    }
    elseif ($mode -cne 'token') { throw 'Unknown access mode.' }

    $target = $address.ToString()
    if ($target -eq '0.0.0.0') { $target = '127.0.0.1' }
    if ($target -eq '::') { $target = '::1' }
    if ($target.Contains(':')) { $target = "[$target]" }
    return [pscustomobject]@{
        Bind = $bind
        Port = $number
        Mode = $mode
        Arguments = $arguments
        BaseUrl = "http://$($target):$number"
    }
}

function Read-BeeBoxSnapshot([string]$Path) {
    try { $bytes = [IO.File]::ReadAllBytes($Path) }
    catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { return $null }
    try { $text = [Text.UTF8Encoding]::new($false, $true).GetString($bytes) }
    catch { throw 'Service settings must be valid UTF-8.' }
    if (-not $text -or $text -match '[\uFEFF\0\v\f\u0085\u2028\u2029]|\r(?!\n)') {
        throw 'Ambiguous service file. Verify UTF-8 without BOM and line endings.'
    }
    return $text
}

function Get-BeeBoxInstallPlan($File, $Xml, $Options, [switch]$DryRun) {
    $unverified = $false
    try { $original = Read-BeeBoxSnapshot $File }
    catch [UnauthorizedAccessException] {
        if (-not $DryRun) { throw }
        $original = $null
        $unverified = $true
    }
    try { $definition = Read-BeeBoxSnapshot $Xml }
    catch [UnauthorizedAccessException] {
        if (-not $DryRun) { throw }
        $definition = $null
        $unverified = $true
    }
    $previous = '-m backend.server --host 0.0.0.0 --port 17494'
    $name = 'BeeBox'
    if ($definition) {
        if (-not $original -and -not $unverified) { throw 'WinSW settings missing. Check the settings path.' }
        try { $document = [xml]$definition } catch { throw 'Invalid WinSW service definition.' }
        if ($document.SelectNodes('/service/arguments').Count -ne 1 -or -not $document.service.id) {
            throw 'Missing service ID or ambiguous WinSW arguments.'
        }
        $previous = [string]$document.service.arguments
        $name = [string]$document.service.id
    }
    $values = ConvertFrom-BeeBoxEnvLines ($original -split '\r?\n') -Strict
    if ($original) {
        $admin = [string]$values['BEEBOX_API_TOKEN']
        $business = [string]$values['BEEBOX_BUSINESS_TOKEN']
        if (-not $admin.Trim() -or ($values.Contains('BEEBOX_BUSINESS_TOKEN') -and
            (-not $business.Trim() -or $business.Trim() -ceq $admin.Trim()))) {
            throw 'Verify existing administrator and business credentials.'
        }
    }
    return [pscustomobject]@{
        File = $File
        Xml = $Xml
        Unverified = $unverified
        Original = $original
        Definition = $definition
        Name = $name
        Settings = $values
        Listener = Resolve-BeeBoxListener $previous $Options
    }
}

function Write-BeeBoxAccessSummary($Plan) {
    if ($Plan.Unverified) {
        Write-Warn 'Business access: unverified. Access denied reading existing configuration. Preview may show defaults.'
    }
    else { Write-Info "Business access: $($Plan.Listener.Mode)" }
}

function Assert-BeeBoxSnapshot($Plan) {
    if ($Plan.Unverified) { throw 'Cannot write an unverified service configuration.' }
    if (-not [object]::Equals((Read-BeeBoxSnapshot $Plan.File), $Plan.Original) -or
        -not [object]::Equals((Read-BeeBoxSnapshot $Plan.Xml), $Plan.Definition)) {
        throw 'Service configuration changed during maintenance. Recheck before retrying.'
    }
}

function Save-BeeBoxSettings($Plan) {
    # Preserve original spelling, quoting and comments for every unchanged entry.
    $body = [string]$Plan.Original
    $old = ConvertFrom-BeeBoxEnvLines ($body -split '\r?\n') -Strict
    foreach ($key in $Plan.Settings.Keys) {
        $value = [string]$Plan.Settings[$key]
        if ($old.Contains($key)) {
            if ($value.Equals($old[$key])) { continue }
            $pattern = "(?im)^ *$key *=.*?(?=\r?$)"
            $body = [regex]::Replace($body, $pattern, [Text.RegularExpressions.MatchEvaluator]{ "$key=$value" })
        }
        else {
            if ($body -and -not $body.EndsWith([Environment]::NewLine)) { $body += [Environment]::NewLine }
            $body += "$key=$value" + [Environment]::NewLine
        }
    }
    $check = ConvertFrom-BeeBoxEnvLines ($body -split '\r?\n') -Strict
    foreach ($key in $Plan.Settings.Keys) {
        if (-not [object]::Equals($check[$key], $Plan.Settings[$key])) { throw 'Ambiguous settings value.' }
    }
    Assert-BeeBoxSnapshot $Plan
    [IO.File]::WriteAllText($Plan.File, $body)
    $Plan.Original = $body
}

function Assert-BeeBoxBind([string]$Address) {
    $ip = ConvertTo-BeeBoxAddress $Address
    if ($ip.ToString() -in '0.0.0.0','::' -or [Net.IPAddress]::IsLoopback($ip)) { return }
    $assigned = Get-NetIPAddress -Type Unicast -AddressState Preferred -ErrorAction Stop
    foreach ($record in $assigned) {
        if ($ip.Equals([Net.IPAddress]::Parse($record.IPAddress))) { return }
    }
    throw 'Listener address is not assigned to this computer.'
}

function Assert-BeeBoxConnection($Server, $Client, $ServiceId, $Wrapper) {
    # Match the established connection, including the ephemeral client port.
    $socket = @{
        State = 'Established'
        LocalAddress = $Server.Address.ToString()
        LocalPort = $Server.Port
        RemoteAddress = $Client.Address.ToString()
        RemotePort = $Client.Port
    }
    $connections = @(Get-NetTCPConnection @socket -ErrorAction Stop)
    if ($connections.Count -ne 1) { throw 'Unverified service connection.' }
    $owner = [uint32]$connections[0].OwningProcess
    $running = @(Get-CimInstance Win32_Service -Property Name, ProcessId, State -ErrorAction Stop |
        Where-Object { $_.State -eq 'Running' -and $_.Name -eq $ServiceId })
    if ($running.Count -ne 1) { throw 'Cannot identify the running service.' }

    # Python may run directly or through the venv launcher. Check PID reuse.
    $created = [datetime]::MaxValue
    foreach ($level in 0..2) {
        if (-not $owner) { break }
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$owner" -ErrorAction Stop -Property @(
            'ParentProcessId', 'ExecutablePath', 'CreationDate'
        )
        if (-not $process.CreationDate -or $process.CreationDate -gt $created) { break }
        if ($owner -eq $running[0].ProcessId) {
            if ($level -and $process.ExecutablePath -eq $Wrapper) { return }
            break
        }
        $owner = [uint32]$process.ParentProcessId
        $created = $process.CreationDate
    }
    throw 'The installed WinSW service does not own this connection.'
}

function Invoke-BeeBoxMaintenance([uri]$Url, $Method, $Token, $ServiceId, $Wrapper, $TimeoutSeconds) {
    # The health and queue endpoints return one JSON body. Never redirect,
    # reconnect, or pass the administrator credential to a system proxy.
    $address = $Url.DnsSafeHost
    Assert-BeeBoxBind $address
    $ip = [Net.IPAddress]::Parse($address)
    $tcp = [Net.Sockets.TcpClient]::new($ip.AddressFamily)
    try {
        $timeout = $TimeoutSeconds * 1000
        if (-not $tcp.ConnectAsync($ip, $Url.Port).Wait($timeout)) { throw 'Connection timeout.' }
        Assert-BeeBoxConnection $tcp.Client.RemoteEndPoint $tcp.Client.LocalEndPoint $ServiceId $Wrapper
        $tcp.SendTimeout = $timeout
        $tcp.ReceiveTimeout = $timeout
        if ($Token -cnotmatch '^[ -~]+\z') { throw 'Invalid administrator credential.' }
        $headers = @(
            "$Method $($Url.AbsolutePath) HTTP/1.1"
            "Host: $($Url.Authority)"
            "Authorization: Bearer $Token"
            'Connection: close'
            'Content-Length: 0'
            ''
            ''
        )
        $data = [Text.Encoding]::ASCII.GetBytes(($headers -join [Environment]::NewLine))
        $stream = $tcp.GetStream()
        $stream.Write($data, 0, $data.Length)
        $reader = [IO.StreamReader]::new($stream, [Text.Encoding]::UTF8)
        try { $reply = $reader.ReadToEnd() -split "\r\n\r\n", 2 }
        finally { $reader.Dispose() }
        if ($reply.Count -ne 2 -or $reply[0] -notmatch '^HTTP/1\.[01] 200 ') {
            throw 'Unexpected service response.'
        }
        return [pscustomobject]@{StatusCode=200; Content=$reply[1]}
    }
    finally { $tcp.Dispose() }
}

function Set-ServiceCommitEnv {
    param(
        [Parameter(Mandatory = $true)]$Plan,
        [Parameter(Mandatory = $true)][string]$Commit
    )
    $Path = $Plan.Xml
    [xml]$document = $Plan.Definition
    $serviceNode = $document.DocumentElement
    if ($null -eq $serviceNode) {
        throw "The WinSW service definition at $Path has no service element."
    }
    $envNode = $null
    foreach ($node in @($serviceNode.env)) {
        if ($null -ne $node -and $node.name -eq 'BEEBOX_GIT_COMMIT') {
            $envNode = $node
            break
        }
    }
    if ($null -eq $envNode) {
        $envNode = $document.CreateElement('env')
        [void]$envNode.SetAttribute('name', 'BEEBOX_GIT_COMMIT')
        [void]$serviceNode.AppendChild($envNode)
    }
    [void]$envNode.SetAttribute('value', $Commit)

    $writerSettings = New-Object System.Xml.XmlWriterSettings
    $writerSettings.Encoding = New-Object System.Text.UTF8Encoding($false)
    $writerSettings.Indent = $true
    Assert-BeeBoxSnapshot $Plan
    $writer = [System.Xml.XmlWriter]::Create($Path, $writerSettings)
    try {
        $document.Save($writer)
    }
    finally {
        $writer.Dispose()
    }
}
