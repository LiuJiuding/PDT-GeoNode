<#
.SYNOPSIS
  Compile and run the standalone number-wheel mapping self-test (no Blender, ~2 s).

.DESCRIPTION
  `interface_number_wheel.hh` is header-only and includes nothing from Blender, so its checks
  compile with `cl.exe` alone: seconds instead of a 30 s incremental build. That is the fast loop
  while changing "which digit is under the cursor".

  The toolchain is assembled by hand (MSVC + newest Windows Kit) instead of `vcvars64`, which
  cannot probe the SDK from the registry in this sandbox - same approach as
  `build_engine_selftest.ps1`. Objects and the exe go to the *build* directory, outside the repo.

  Exit codes: 0 pass, 1 checks failed, 2 compile failed, 3 no toolchain (callers may skip).

.EXAMPLE
  & tools\pdt\tests\build_number_wheel_selftest.ps1
#>
param(
  [switch]$SkipRun,
  [string]$OutDir = ''
)

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\..\pdt_common.ps1"   # $PdtRepo, $PdtBuildDir

function Find-PdtVsRoot {
  $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
  if (Test-Path $vswhere) {
    $found = & $vswhere -latest -products * -property installationPath 2>$null |
      Select-Object -First 1
    if ($found -and (Test-Path $found)) { return $found }
  }
  foreach ($edition in @('Community', 'Professional', 'Enterprise', 'BuildTools')) {
    $guess = Join-Path $env:ProgramFiles "Microsoft Visual Studio\2022\$edition"
    if (Test-Path $guess) { return $guess }
  }
  return ''
}

function Get-PdtNewestDir([string]$Parent, [string]$Filter) {
  if (-not (Test-Path $Parent)) { return '' }
  $hit = Get-ChildItem -Path $Parent -Directory -Filter $Filter -ErrorAction SilentlyContinue |
    Sort-Object Name -Descending | Select-Object -First 1
  if ($hit) { return $hit.FullName }
  return ''
}

$vsRoot = Find-PdtVsRoot
$vcTools = if ($vsRoot) { Get-PdtNewestDir (Join-Path $vsRoot 'VC\Tools\MSVC') '14.*' } else { '' }
$sdkRoot = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10'
$sdkInclude = Get-PdtNewestDir (Join-Path $sdkRoot 'Include') '10.*'
$sdkLib = Get-PdtNewestDir (Join-Path $sdkRoot 'Lib') '10.*'

if (-not $vcTools -or -not $sdkInclude -or -not $sdkLib) {
  Write-Host 'SKIP number-wheel self-test: no MSVC + Windows SDK toolchain found'
  exit 3
}

$cl = Join-Path $vcTools 'bin\Hostx64\x64\cl.exe'
if (-not (Test-Path $cl)) { Write-Host "SKIP: cl.exe not found at $cl"; exit 3 }

if (-not $OutDir) { $OutDir = Join-Path $PdtBuildDir 'number_wheel_selftest' }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$env:INCLUDE = @(
  (Join-Path $vcTools 'include'),
  (Join-Path $sdkInclude 'ucrt'),
  (Join-Path $sdkInclude 'um'),
  (Join-Path $sdkInclude 'shared')
) -join ';'
$env:LIB = @(
  (Join-Path $vcTools 'lib\x64'),
  (Join-Path $sdkLib 'ucrt\x64'),
  (Join-Path $sdkLib 'um\x64')
) -join ';'

$interfaceDir = Join-Path $PdtRepo 'source\blender\editors\interface'
$source = Join-Path $PSScriptRoot 'number_wheel_selftest.cpp'
$exe = Join-Path $OutDir 'number_wheel_selftest.exe'

Write-Host "build: $source"
& $cl /nologo /std:c++20 /EHsc /W0 /O2 "/I$interfaceDir" "/Fe$exe" "/Fo$OutDir\\" $source 2>&1 |
  Where-Object { $_ -match 'error|warning C' } | Select-Object -First 20 | ForEach-Object { Write-Host "  $_" }
if ($LASTEXITCODE -ne 0) {
  Write-Host "FAIL number-wheel self-test: compile error (exit=$LASTEXITCODE)"
  exit 2
}

if (-not $SkipRun) {
  & $exe
  $code = $LASTEXITCODE
  if ($code -ne 0) { Write-Host "FAIL number-wheel self-test (exit=$code)"; exit 1 }
}

exit 0
