# Exercise the distributed files only. The source tree must not be on the server's path.
$ErrorActionPreference = 'Stop'
$demo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../demo')).Path
$base = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).Path
$name = "OmniSpace demo " + [guid]::NewGuid()
$temp = Join-Path $base $name
New-Item -ItemType Directory -Path $temp | Out-Null
try {
    $archive = Join-Path $temp 'OmniSpace-demo.zip'
    tar.exe -a -cf $archive -C $demo start-demo.cmd scripts/serve-static.ps1 site
    if ($LASTEXITCODE) { throw 'Could not package the demo.' }
    tar.exe -xf $archive -C $temp
    if ($LASTEXITCODE) { throw 'Could not extract the demo.' }

    $launcher = Get-Content -Raw -LiteralPath (Join-Path $temp 'start-demo.cmd')
    if (!$launcher.Contains('%~dp0scripts\serve-static.ps1')) { throw 'Unexpected launcher path.' }
    $server = Start-Process -FilePath powershell.exe -WorkingDirectory $temp -WindowStyle Hidden -PassThru `
        -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File .\scripts\serve-static.ps1 -Port 14180'
    try {
        $url = 'http://127.0.0.1:14180'
        for ($attempt = 0; $attempt -lt 20; $attempt++) {
            if ($server.HasExited) { throw 'Preview server exited during startup.' }
            try {
                $page = Invoke-WebRequest "$url/" -UseBasicParsing -TimeoutSec 5
                break
            } catch { Start-Sleep -Milliseconds 250 }
        }
        if (!$page -or $page.Content -notmatch '/quanyu/space-card.js') { throw 'Missing demo entry point.' }
        if ($page.Content -notmatch '/quanyu/spatial/space-twin-view.js') { throw 'Missing spatial view entry point.' }
        $assets = @(
            'frontend_latest/main.js', 'quanyu/space-card.js', 'quanyu/vendor/three.module.js', 'quanyu/vendor/LICENSE',
            'quanyu/spatial/space-twin-view.js', 'quanyu/spatial/space-twin-view.css', 'quanyu/spatial/twin-scene.js',
            'quanyu/spatial/three.module.js', 'quanyu/spatial/GLTFLoader.js', 'quanyu/spatial/BufferGeometryUtils.js',
            'quanyu/residential-reference/floorplan-type-a-original.png', 'quanyu/residential-reference/whole-home.png',
            'quanyu/residential-reference/public-zone.png', 'quanyu/residential-reference/bedrooms.png',
            'quanyu/residential-reference/service-rooms.png'
        )
        foreach ($fixture in 'spatial-model', 'residential-approval') {
            $model = Invoke-RestMethod "$url/quanyu/$fixture.fixture.json" -TimeoutSec 10
            $resources = @($model.resources | Where-Object { $_.kind -eq 'gltf' })
            if (!$resources.Count) { throw "Missing model in $fixture" }
            foreach ($resource in $resources) {
                if ($resource.uri -notmatch '^\./assets/[\w.-]+\.glb$') { throw "Unexpected model URI in $fixture" }
                $assets += 'quanyu/spatial/' + $resource.uri.Substring(2)
            }
        }
        foreach ($asset in $assets) {
            $response = Invoke-WebRequest "$url/$asset" -Method Head -UseBasicParsing
            if ([long](@($response.Headers['Content-Length'])[0]) -le 0) { throw "Empty asset: $asset" }
            if ($asset.EndsWith('.glb') -and @($response.Headers['Content-Type'])[0] -ne 'model/gltf-binary') {
                throw "Incorrect model content type: $asset"
            }
        }
        Write-Host 'Verified offline demo package and HTTP assets.'
    } finally {
        if (!$server.HasExited) { $server.Kill(); $server.WaitForExit() }
    }
} finally {
    $folder = Get-Item -LiteralPath $temp -Force
    if (!$folder.LinkType -and $folder.FullName -eq (Join-Path $base $name)) {
        Remove-Item -LiteralPath $folder.FullName -Recurse -Force
    }
}
