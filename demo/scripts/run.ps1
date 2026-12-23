param(
    [string]$UpstreamSource,
    [switch]$BuildOnly,
    [int]$Port = 4180
)
$ErrorActionPreference = 'Stop'
$revision = 'd8751e5b89e23cd1e9fef44af25288e4a4b915b2'
$demoRoot = Split-Path -Parent $PSScriptRoot
$build = Join-Path $demoRoot '.frontend'
$installed = Join-Path $build 'node_modules/.bin/gulp.cmd'
$output = Join-Path $build 'demo/dist'
$site = Join-Path $demoRoot 'site'
$archive = Join-Path $demoRoot ".frontend-$revision.tar.gz"
# A leftover archive indicates an interrupted download or extraction.
if ((Test-Path -LiteralPath $archive) -or !(Test-Path -LiteralPath (Join-Path $build 'package.json'))) {
    if ($UpstreamSource) {
        $upstreamPackage = Get-FileHash -LiteralPath (Join-Path $UpstreamSource 'package.json') -Algorithm SHA256
        if ($upstreamPackage.Hash -ne '24E9D3DF6070385346B3E5584BB8BB16703D2915AE706C26D7B87800DF08BDB7') { throw '本地源码与演示所用的 Home Assistant 版本不同。' }
        robocopy $UpstreamSource $build /E /XD .git node_modules build dist hass_frontend /NFL /NDL /NJH /NJS /NP
        if ($LASTEXITCODE -ge 8) { throw '无法复制 Home Assistant 前端源码。' }
    } else {
        New-Item -ItemType Directory -Path $build -Force | Out-Null
        curl.exe -fL --retry 2 --output $archive "https://codeload.github.com/home-assistant/frontend/tar.gz/$revision"
        if ($LASTEXITCODE -ne 0) { throw '无法下载 Home Assistant 前端源码。' }
        # These upstream editor symlinks require extra privileges on Windows.
        tar.exe -xf $archive --strip-components 1 -C $build --exclude '*/.claude/skills' --exclude '*/.github/copilot-instructions.md' --exclude '*/CLAUDE.md'
        if ($LASTEXITCODE -ne 0) { throw '无法解包 Home Assistant 前端源码。' }
        Remove-Item -LiteralPath $archive
    }
}
Push-Location $build
try {
    if (!(Test-Path -LiteralPath $installed)) {
        npx --yes pnpm@12.11.1 install --frozen-lockfile --ignore-scripts --fetch-timeout=240000 --network-concurrency=4
        if ($LASTEXITCODE -ne 0) { throw 'Home Assistant 前端依赖安装失败。' }
    }
    python (Join-Path $PSScriptRoot 'apply-overlay.py') $build
    if ($LASTEXITCODE -ne 0) { throw '全域智联演示扩展应用失败。' }
    $env:SKIP_FETCH_NIGHTLY_TRANSLATIONS = '1'
    $env:NODE_OPTIONS = '--max-old-space-size=6144'
    & $installed translations-enable-merge-backend gen-icons-json build-translations build-locale-data copy-static-demo gen-pages-demo-dev --series
    if ($LASTEXITCODE -ne 0) { throw 'Home Assistant 静态资源准备失败。' }
    node (Join-Path $PSScriptRoot 'build-modern.cjs')
    if ($LASTEXITCODE -ne 0) { throw 'Home Assistant Demo 构建失败。' }
    robocopy $output $site /E /XD frontend_es5 /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -ge 8) { throw '无法更新静态预览。' }
} finally { Pop-Location }
if (!$BuildOnly) {
    & (Join-Path $PSScriptRoot 'serve-static.ps1') -Port $Port
}
# Robocopy returns 1 when it successfully copies files. Report success to CI.
exit 0
