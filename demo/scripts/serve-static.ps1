param([ValidateRange(1024, 65535)][int]$Port = 4180, [switch]$Open)

$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath((Join-Path (Split-Path -Parent $PSScriptRoot) 'site'))
if (!(Test-Path -LiteralPath (Join-Path $root 'index.html') -PathType Leaf) -or !(Test-Path -LiteralPath (Join-Path $root 'frontend_latest/main.js') -PathType Leaf)) {
    throw 'Demo files are missing. Extract the entire ZIP, or build from source with .\scripts\run.ps1 -BuildOnly in demo/.'
}

$prefix = $root + [IO.Path]::DirectorySeparatorChar
$types = @{
    '.js' = 'text/javascript'; '.mjs' = 'text/javascript'; '.html' = 'text/html; charset=utf-8'
    '.json' = 'application/json'; '.css' = 'text/css'; '.svg' = 'image/svg+xml'
    '.png' = 'image/png'; '.jpg' = 'image/jpeg'; '.jpeg' = 'image/jpeg'; '.ico' = 'image/x-icon'
    '.webp' = 'image/webp'; '.woff' = 'font/woff'; '.woff2' = 'font/woff2'; '.wasm' = 'application/wasm'
    '.mp3' = 'audio/mpeg'; '.mp4' = 'video/mp4'; '.avif' = 'image/avif'
    '.glb' = 'model/gltf-binary'
}
$lastPort = if ($Open) { [Math]::Min($Port + 10, 65535) } else { $Port }
foreach ($candidatePort in $Port..$lastPort) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $candidatePort)
    $listener.ExclusiveAddressUse = $true
    try {
        $listener.Start()
        break
    } catch [Net.Sockets.SocketException] {
        $listener.Stop()
        if ($candidatePort -eq $lastPort -or $_.Exception.SocketErrorCode -notin @('AddressAlreadyInUse', 'AccessDenied')) { throw }
    }
}
try {
    $url = 'http://127.0.0.1:{0}/#/lovelace/spaces' -f $candidatePort
    Write-Host "Demo: $url (Ctrl+C to stop)"
    if ($Open) { Start-Process $url }
    while ($true) {
        if (!$listener.Pending()) { Start-Sleep -Milliseconds 20; continue }
        $client = $listener.AcceptTcpClient()
        try {
            $client.ReceiveTimeout = 1500
            $client.SendTimeout = 5000
            $stream = $client.GetStream()
            $reader = [IO.StreamReader]::new($stream, [Text.Encoding]::ASCII, $false, 1024, $true)
            try {
                $request = $reader.ReadLine()
                for ($i = 0; $i -lt 100 -and $reader.ReadLine(); $i++) {}
            } finally { $reader.Dispose() }
            if ($request -notmatch '^(GET|HEAD) (/\S*) HTTP/1\.[01]$') { continue }
            $headOnly = $Matches[1] -eq 'HEAD'
            $relative = [Uri]::UnescapeDataString(($Matches[2] -split '[?#]', 2)[0]).TrimStart('/')
            if ($relative -match '[:\\]') { continue }
            $file = [IO.Path]::GetFullPath([IO.Path]::Combine($root, $relative))
            if ($file -ne $root -and !$file.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { continue }
            if ($file -eq $root -or (!(Test-Path -LiteralPath $file -PathType Leaf) -and ![IO.Path]::HasExtension($relative))) {
                $file = Join-Path $root 'index.html'
            }
            if (Test-Path -LiteralPath $file -PathType Leaf) {
                $content = [IO.File]::ReadAllBytes($file)
                $type = $types[[IO.Path]::GetExtension($file)]
                if (!$type) { $type = 'application/octet-stream' }
                $status = '200 OK'
            } else {
                $status = '404 Not Found'
                $type = 'text/plain'
                $content = [Text.Encoding]::ASCII.GetBytes('Not found')
            }
            $crlf = [string][char]13 + [char]10
            $headers = [Text.Encoding]::ASCII.GetBytes((@("HTTP/1.1 $status", "Content-Type: $type", "Content-Length: $($content.Length)", 'Connection: close', 'X-Content-Type-Options: nosniff', '', '') -join $crlf))
            $stream.Write($headers, 0, $headers.Length)
            if (!$headOnly) { $stream.Write($content, 0, $content.Length) }
        } catch [IO.IOException] {
            # The browser may cancel a request during navigation.
        } catch [ArgumentException] {
            # Ignore invalid request paths.
        } finally { $client.Dispose() }
    }
} finally { $listener.Stop() }
