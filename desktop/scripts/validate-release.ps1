param(
    [Parameter(Mandatory = $true)]
    [string]$ReleaseDir,
    [switch]$Signed
)

$ErrorActionPreference = 'Stop'
$release = (Resolve-Path -LiteralPath $ReleaseDir).Path
$manifestPath = Join-Path $release 'release-manifest.json'
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ([bool]$manifest.signed -ne $Signed.IsPresent) {
    throw 'Release manifest signing state does not match the requested validation mode.'
}

foreach ($artifact in $manifest.artifacts) {
    $file = Join-Path $release $artifact.name
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        throw "Release artifact is missing: $($artifact.name)"
    }
    $actual = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $artifact.sha256.ToLowerInvariant()) {
        throw "SHA-256 mismatch for $($artifact.name)"
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $file
    if ($Signed.IsPresent -and $signature.Status -ne [System.Management.Automation.SignatureStatus]::Valid) {
        throw "Production artifact is not validly signed: $($artifact.name)"
    }
    if ($Signed.IsPresent -and
        (-not $env:VSB_AZURE_SIGN_PUBLISHER -or
         $signature.SignerCertificate.Subject -notmatch [regex]::Escape($env:VSB_AZURE_SIGN_PUBLISHER))) {
        throw "Production artifact publisher does not match the allowed publisher: $($artifact.name)"
    }
    if (-not $Signed.IsPresent -and $artifact.name -notmatch '-UNSIGNED\.exe$') {
        throw "Unsigned artifact is not clearly labelled: $($artifact.name)"
    }
}

if (-not $manifest.sbom -or -not $manifest.sbom.name -or -not $manifest.sbom.sha256) {
    throw 'Release manifest is missing its CycloneDX SBOM record.'
}
$sbomPath = Join-Path $release $manifest.sbom.name
if (-not (Test-Path -LiteralPath $sbomPath -PathType Leaf)) {
    throw 'Release CycloneDX SBOM is missing.'
}
$sbomHash = (Get-FileHash -LiteralPath $sbomPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($sbomHash -ne $manifest.sbom.sha256.ToLowerInvariant()) {
    throw 'Release CycloneDX SBOM hash does not match the manifest.'
}
$sbom = Get-Content -LiteralPath $sbomPath -Raw | ConvertFrom-Json
if ($sbom.bomFormat -ne 'CycloneDX' -or $sbom.specVersion -ne '1.5' -or $sbom.components.Count -lt 100) {
    throw 'Release CycloneDX SBOM is invalid or incomplete.'
}

if ($Signed.IsPresent) {
    foreach ($field in @('canary_owner', 'monitoring_owner', 'rollback_owner')) {
        if (-not $manifest.promotion.$field) {
            throw "Signed release manifest is missing promotion owner: $field"
        }
    }
    foreach ($field in @(
        'windows_10_vm', 'windows_11_vm', 'memory_soak_8h',
        'runtime_soak_24h', 'rollback', 'accessibility', 'security', 'defect_gate'
    )) {
        if (-not $manifest.promotion.evidence.$field) {
            throw "Signed release manifest is missing gate evidence: $field"
        }
    }
}

$unpacked = Join-Path $release 'win-unpacked'
$runtime = Join-Path $unpacked 'resources\runtime'
foreach ($required in @(
    (Join-Path $runtime 'frontend\index.html'),
    (Join-Path $runtime 'backend\VisualSqlBuilderBackend.exe'),
    (Join-Path $runtime 'parser\TsqlParserService.exe'),
    (Join-Path $runtime 'prerequisites\VsbPrerequisiteHelper.exe')
)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Packaged runtime resource is missing: $required"
    }
}

$forbidden = Get-ChildItem -LiteralPath $runtime -Recurse -File | Where-Object {
    $_.Name -match '^(app\.db|\.env|.*\.log)$'
}
if ($forbidden) {
    throw "Private data was included in the packaged runtime: $($forbidden.FullName -join ', ')"
}

foreach ($name in @('vc_redist.x64.exe', 'msodbcsql18-x64.msi')) {
    $file = Join-Path $runtime "prerequisites\$name"
    $signature = Get-AuthenticodeSignature -LiteralPath $file
    if (($signature.Status -ne [System.Management.Automation.SignatureStatus]::Valid) -or
        ($signature.SignerCertificate.Subject -notmatch 'Microsoft Corporation')) {
        throw "Bundled Microsoft prerequisite is not validly signed: $name"
    }
}

if ($Signed.IsPresent) {
    $updateManifest = Join-Path $release 'latest.yml'
    if (-not (Test-Path -LiteralPath $updateManifest -PathType Leaf)) {
        throw 'Signed release is missing latest.yml.'
    }
    $stagingLine = Select-String -LiteralPath $updateManifest -Pattern '^stagingPercentage:\s*(5|25|100)\s*$'
    if (-not $stagingLine) {
        throw 'Signed release stagingPercentage must be 5, 25, or 100.'
    }
    $productionExecutables = @(
        Get-ChildItem -LiteralPath $unpacked -Recurse -File -Include '*.exe', '*.dll'
        Get-ChildItem -LiteralPath $release -File -Filter '*.exe'
    )
    foreach ($file in $productionExecutables) {
        $signature = Get-AuthenticodeSignature -LiteralPath $file.FullName
        if ($signature.Status -ne [System.Management.Automation.SignatureStatus]::Valid) {
            throw "Production executable is not validly signed: $($file.FullName)"
        }
    }
}

Write-Output "Release validation passed (signed=$($Signed.IsPresent), artifacts=$($manifest.artifacts.Count))."
