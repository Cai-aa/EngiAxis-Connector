param(
    [ValidateRange(2019, 2027)]
    [int[]]$Year = (2019..2027),
    [switch]$UpdatePrebuilt
)

$ErrorActionPreference = 'Stop'
$project = Join-Path $PSScriptRoot 'plugin\AutoCAD.Agent.csproj'
$prebuiltDir = Join-Path $PSScriptRoot 'plugin\prebuilt'
$output = Join-Path $PSScriptRoot ('outputs\autocad-builds-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $output -Force | Out-Null

$results = foreach ($release in ($Year | Sort-Object -Unique)) {
    $runtimes = switch ($release) {
        2025 { '8'; '10' }
        2026 { '8'; '10' }
        2027 { '10' }
        default { 'framework' }
    }
    foreach ($runtime in $runtimes) {
        $tfm = switch ($release) {
            2019 { 'net47' }
            2020 { 'net47' }
            2021 { 'net48' }
            2022 { 'net48' }
            2023 { 'net48' }
            2024 { 'net48' }
            2025 { if ($runtime -eq '10') { 'net10.0-windows' } else { 'net8.0-windows' } }
            2026 { if ($runtime -eq '10') { 'net10.0-windows' } else { 'net8.0-windows' } }
            2027 { 'net10.0-windows' }
        }
        $variantName = "$release-$tfm"
        $variant = Join-Path (Join-Path $output $release.ToString()) $runtime
        $log = Join-Path $output "$release-$runtime.log"
        $options = @("-p:AutoCADVersion=$release", '-p:UseAutoCADNuGet=true')
        if ($runtime -ne 'framework') { $options += "-p:AutoCADRuntime=$runtime" }
        & dotnet build $project -c Release --nologo -o $variant @options *> $log
        $built = $LASTEXITCODE -eq 0
        $dll = Join-Path $variant 'AutoCAD.Agent.dll'
        $built = $built -and (Test-Path -LiteralPath $dll -PathType Leaf)
        if ($built) {
            $extras = @(Get-ChildItem -LiteralPath $variant -Filter '*.dll' | Where-Object Name -ne 'AutoCAD.Agent.dll')
            if ($extras.Count -gt 0) {
                $built = $false
                Add-Content -LiteralPath $log -Value ("Unexpected extra DLLs in output: " + (($extras | ForEach-Object { $_.Name }) -join ', '))
            }
        }
        if ($built -and $UpdatePrebuilt) {
            $dest = Join-Path $prebuiltDir $variantName
            New-Item -ItemType Directory -Path $dest -Force | Out-Null
            Copy-Item -LiteralPath $dll -Destination (Join-Path $dest 'AutoCAD.Agent.dll') -Force
        }
        Write-Host "$release / $runtime ($tfm) / $(if ($built) { 'OK' } else { 'FAILED' })"
        if (!$built) { Get-Content -LiteralPath $log -Tail 25 | Out-Host }
        [pscustomobject]@{ year = $release; runtime = $runtime; tfm = $tfm; built = $built; dll = if ($built) { $dll } else { $null }; log = $log }
    }
}

ConvertTo-Json -InputObject @($results) | Set-Content -LiteralPath (Join-Path $output 'build-results.json') -Encoding UTF8
Write-Host "Build results in $output"
if ($results.built -contains $false) { throw 'At least one AutoCAD plugin build failed.' }
