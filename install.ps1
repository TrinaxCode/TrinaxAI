param(
  [switch]$Interactive,
  [switch]$NonInteractive,
  [switch]$NoModels,
  [switch]$NoVision,
  [switch]$NoVoice,
  [switch]$NoAutostart,
  [switch]$NoAutoUpdate,
  [switch]$NoStart,
  [switch]$DryRun,
  [switch]$LanSystem,
  [switch]$LanAccess,
  [switch]$NoLanAccess,
  [switch]$PreferencesCollected,
  [string]$InstallDir = "",
  [string]$SourceUrl = "",
  [string]$SourceSha256 = "",
  [ValidateSet("8gb", "16gb", "32gb", "64gb")]
  [string]$Profile = "",
  [ValidateSet("en", "es")]
  [string]$Language = ""
)

<# 
TrinaxAI - Windows one-command installer
Run in PowerShell:
  $ErrorActionPreference = "Stop"
  $version = "1.5.2"; $base = "https://github.com/TrinaxCode/TrinaxAI/releases/download/v$version"
  $installer = Join-Path $env:TEMP "TrinaxAI-$version-installer.ps1"; $manifest = Join-Path $env:TEMP "TrinaxAI-$version-SHA256SUMS"
  Invoke-WebRequest -Uri "$base/TrinaxAI-$version-installer.ps1" -OutFile $installer; Invoke-WebRequest -Uri "$base/SHA256SUMS" -OutFile $manifest
  $line = Get-Content -LiteralPath $manifest | Where-Object { $fields = $_ -split '\s+'; $fields.Count -ge 2 -and (($fields[1] -replace '^\*', '') -eq "TrinaxAI-$version-installer.ps1") } | Select-Object -First 1; $expected = if ($line) { ($line -split '\s+')[0] } else { "" }
  $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $installer).Hash; if ($expected -notmatch '^[0-9a-fA-F]{64}$' -or $actual -ine $expected) { throw "Installer SHA-256 verification failed." }
  Get-Content -Path $installer; & $installer
# SHA-256 verification is mandatory; detached GPG verification is optional only
# with an independently trusted fingerprint (same-release keys are not an
# authenticity anchor; use the pinned public key in docs/RELEASE_SIGNING.md).
#>

$ErrorActionPreference = "Stop"
# TRINAXAI_LAN_ACCESS=1|0 answers the network-access question without a flag.
if (-not $LanAccess -and -not $NoLanAccess) {
  switch -Regex (("$($env:TRINAXAI_LAN_ACCESS)").ToLowerInvariant()) {
    '^(1|true|yes|on)$' { $LanAccess = $true }
    '^(0|false|no|off)$' { $NoLanAccess = $true }
  }
}
$LanguageExplicit = -not [string]::IsNullOrWhiteSpace($Language) -or -not [string]::IsNullOrWhiteSpace($env:TRINAXAI_LANG)
if ([string]::IsNullOrWhiteSpace($Language)) { $Language = if ($env:TRINAXAI_LANG -match '^es') { 'es' } elseif ((Get-Culture).Name -match '^es') { 'es' } else { 'en' } }
function T($English, $Spanish) { if ($Language -eq 'es') { return $Spanish }; return $English }
if (-not $LanguageExplicit -and -not $NonInteractive -and -not $DryRun -and -not $PreferencesCollected) {
  $LanguageReply = Read-Host "Select language / Selecciona idioma [en/es, default: $Language]"
  if ($LanguageReply -match '^es') { $Language = 'es' } elseif ($LanguageReply -match '^en') { $Language = 'en' }
}
$ReleaseVersion = if (-not [string]::IsNullOrWhiteSpace($env:TRINAXAI_RELEASE_VERSION)) { $env:TRINAXAI_RELEASE_VERSION } else { "1.5.2" }
if ($ReleaseVersion -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$') { throw (T "Invalid TrinaxAI release version: $ReleaseVersion" "Versión de lanzamiento de TrinaxAI no válida: $ReleaseVersion") }
$DefaultSourceArchiveName = "TrinaxAI-$ReleaseVersion.zip"
$DefaultSourceArchiveUrl = "https://github.com/TrinaxCode/TrinaxAI/releases/download/v$ReleaseVersion/$DefaultSourceArchiveName"

function Write-Step($Text) { Write-Host "`n=== $Text ===`n" -ForegroundColor Blue }
function Write-Ok($Text) { Write-Host "  [OK] $Text" -ForegroundColor Green }
function Write-Warn($Text) { Write-Host "  [!] $Text" -ForegroundColor Yellow }
function Test-Cmd($Name) { return $null -ne (Get-Command $Name -ErrorAction SilentlyContinue) }
function Test-IsAdmin {
  try {
    $Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $Principal = New-Object Security.Principal.WindowsPrincipal($Identity)
    return $Principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
  } catch {
    return $false
  }
}
function Update-ProcessPath {
  $MachinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
  $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
  $ExtraPaths = @(
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312"),
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\Scripts"),
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311"),
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\Scripts"),
    (Join-Path $env:ProgramFiles "Python312"),
    (Join-Path $env:ProgramFiles "Python312\Scripts"),
    (Join-Path $env:ProgramFiles "Python311"),
    (Join-Path $env:ProgramFiles "Python311\Scripts"),
    (Join-Path $env:LOCALAPPDATA "Programs\Ollama"),
    (Join-Path $env:ProgramFiles "Ollama")
  ) | Where-Object { $_ -and (Test-Path $_) }
  $Seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
  $Paths = [Collections.Generic.List[string]]::new()
  foreach ($PathList in (@($env:Path, $MachinePath, $UserPath) + $ExtraPaths)) {
    foreach ($Entry in @([string]$PathList -split ";")) {
      $Entry = $Entry.Trim()
      if ($Entry -and $Seen.Add($Entry)) { $Paths.Add($Entry) }
    }
  }
  $env:Path = $Paths -join ";"
}
function Set-EnvFileValue($Path, $Key, $Value) {
  $Line = "$Key=$Value"
  $Lines = @()
  if (Test-Path $Path) {
    $Lines = Get-Content -LiteralPath $Path
  }
  $Updated = $false
  $Next = @()
  foreach ($Existing in $Lines) {
    if ($Existing -match "^\s*$([regex]::Escape($Key))=") {
      $Next += $Line
      $Updated = $true
    } else {
      $Next += $Existing
    }
  }
  if (-not $Updated) { $Next += $Line }
  $Next | Set-Content -Encoding UTF8 -LiteralPath $Path
}
function Test-PythonCandidate($Exe, [string[]]$PythonArgs = @()) {
  try {
    $InvocationArgs = @($PythonArgs) + @("-c", "import sys; print(sys.executable)")
    $Output = & $Exe @InvocationArgs 2>$null
    return ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($Output | Select-Object -First 1)))
  } catch {
    return $false
  }
}
function Get-PythonCommand {
  $LocalPython312 = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
  $LocalPython311 = Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"
  $ProgramPython312 = Join-Path $env:ProgramFiles "Python312\python.exe"
  $ProgramPython311 = Join-Path $env:ProgramFiles "Python311\python.exe"
  $Candidates = @(
    @{ Exe = "py"; Args = @("-3.12") },
    @{ Exe = "py"; Args = @("-3.11") },
    @{ Exe = "py"; Args = @("-3") },
    @{ Exe = $LocalPython312; Args = @() },
    @{ Exe = $LocalPython311; Args = @() },
    @{ Exe = $ProgramPython312; Args = @() },
    @{ Exe = $ProgramPython311; Args = @() },
    @{ Exe = "python"; Args = @() },
    @{ Exe = "python3"; Args = @() }
  )
  foreach ($Candidate in $Candidates) {
    if ((Test-Cmd $Candidate.Exe) -and (Test-PythonCandidate -Exe $Candidate.Exe -PythonArgs $Candidate.Args)) {
      return $Candidate
    }
  }
  return $null
}
function Invoke-Python($PythonCommand, [string[]]$PythonArgs) {
  $Exe = $PythonCommand.Exe
  $InvocationArgs = @($PythonCommand.Args) + @($PythonArgs)
  & $Exe @InvocationArgs
  $ExitCode = $LASTEXITCODE
  if ($ExitCode -ne 0) {
    throw (T "Python command failed with exit code ${ExitCode}: $Exe $($PythonArgs -join ' ')" "El comando de Python falló con el código de salida ${ExitCode}: $Exe $($PythonArgs -join ' ')")
  }
}
function Normalize-Profile($Value, $Fallback) {
  $Text = ""
  if ($null -ne $Value) { $Text = [string]$Value }
  switch ($Text.ToLowerInvariant()) {
    "8gb" { return "8gb" }
    "low" { return "8gb" }
    "lite" { return "8gb" }
    "16gb" { return "16gb" }
    "medium" { return "16gb" }
    "normal" { return "16gb" }
    "32gb" { return "32gb" }
    "max" { return "32gb" }
    "high" { return "32gb" }
    "64gb" { return "64gb" }
    "ultra" { return "64gb" }
    default { return $Fallback }
  }
}
function Read-ModelValue($Label, $Default) {
  $Value = Read-Host "$Label [$Default]"
  if ([string]::IsNullOrWhiteSpace($Value)) { return $Default }
  return $Value.Trim()
}
function Read-YesNo($Prompt, [bool]$DefaultYes = $true) {
  if ($NonInteractive) { return $DefaultYes }
  $Suffix = if ($Language -eq 'es') { if ($DefaultYes) { "[S/n]" } else { "[s/N]" } } else { if ($DefaultYes) { "[Y/n]" } else { "[y/N]" } }
  $Reply = Read-Host "$Prompt $Suffix"
  if ([string]::IsNullOrWhiteSpace($Reply)) { return $DefaultYes }
  if ($Language -eq 'es') { return ($Reply -match "^[YySs]") }
  return ($Reply -match "^[Yy]")
}
function Install-WingetPackage($Id, $Name) {
  if (-not (Test-Cmd winget)) { return $false }
  if (Test-Cmd $Name) { return $true }
  Write-Host (T "  Installing $Id with winget..." "  Instalando $Id con winget...")
  winget install --id $Id --silent --accept-package-agreements --accept-source-agreements
  if ($LASTEXITCODE -ne 0) {
    Write-Warn (T "winget could not install $Id automatically." "winget no pudo instalar $Id automáticamente.")
    return $false
  }
  Update-ProcessPath
  return $true
}
function Get-OllamaCommand {
  Update-ProcessPath
  $Candidates = @(
    "ollama",
    (Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"),
    (Join-Path $env:ProgramFiles "Ollama\ollama.exe")
  )
  foreach ($Candidate in $Candidates) {
    if ($Candidate -and (Test-Cmd $Candidate)) {
      return $Candidate
    }
  }
  return $null
}
function Invoke-DownloadFile($Url, $OutFile) {
  $Parent = Split-Path -Parent $OutFile
  if ($Parent -and -not (Test-Path $Parent)) {
    New-Item -ItemType Directory -Force -Path $Parent | Out-Null
  }
  try {
    Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing -TimeoutSec 120
    return $true
  } catch {
    Write-Warn (T "Download failed: $Url" "Error al descargar: $Url")
    Write-Warn ((T "Details" "Detalles") + ": " + $_.Exception.Message)
    return $false
  }
}
function Invoke-NativeChecked([string]$FilePath, [string[]]$Arguments, [string]$Label) {
  & $FilePath @Arguments
  $ExitCode = $LASTEXITCODE
  if ($ExitCode -ne 0) { throw (T "$Label failed with exit code $ExitCode." "$Label falló con el código de salida $ExitCode.") }
}
function Get-HardwareRecommendations($PythonCommand, [string]$RequestedProfile) {
  $Code = @'
import json
import sys
from trinaxai_core import detect_hardware, model_recommendations, select_profile
hardware = detect_hardware()
detected = select_profile(hardware)
requested = sys.argv[1].strip()
profile = requested if requested in {"8gb", "16gb", "32gb", "64gb"} else detected
recommendations = model_recommendations(hardware, profile=profile)
large = profile in {"32gb", "64gb"}
print(json.dumps({
    "detected_profile": detected,
    "profile": profile,
    "ram_gb": round(float(hardware.get("ram", {}).get("total_bytes") or 0) / 1_000_000_000),
    "general": recommendations["general"],
    "code": recommendations["code"],
    "deep": recommendations["deep"],
    "fast": recommendations["fast"],
    "embed_preset": "quality" if large else "balanced",
    "embed": "qwen3-embedding:4b" if large else "qwen3-embedding:0.6b",
    "embed_dims": 2560 if large else 1024,
    "embed_batch": 16 if profile == "64gb" else 8 if profile != "8gb" else 1,
    "embed_keep_alive": "30m" if large else "0s" if profile == "8gb" else "15m",
}))
'@
  $InvocationArgs = @($PythonCommand.Args) + @("-c", $Code, $RequestedProfile)
  $Output = & $PythonCommand.Exe @InvocationArgs 2>$null
  if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace(($Output -join ""))) {
    throw (T "Could not detect hardware or calculate model recommendations." "No se pudo detectar el hardware ni calcular las recomendaciones de modelos.")
  }
  try {
    return (($Output -join "`n") | ConvertFrom-Json)
  } catch {
    throw ((T "Could not parse hardware recommendations" "No se pudieron analizar las recomendaciones de hardware") + ": $($_.Exception.Message)")
  }
}
function Get-ValidatedRemoteArchiveUrl([string]$Url) {
  $Parsed = $null
  if (-not [Uri]::TryCreate($Url, [UriKind]::Absolute, [ref]$Parsed)) {
    throw (T "Source archive URL is not absolute: $Url" "La URL del archivo fuente no es absoluta: $Url")
  }
  if ($Parsed.Scheme -ne "https" -or $Parsed.UserInfo -or $Parsed.Query -or $Parsed.Fragment) {
    throw (T "Source archive URL must be a plain HTTPS URL without credentials or query data." "La URL del archivo fuente debe ser una URL HTTPS simple, sin credenciales ni datos de consulta.")
  }
  return $Parsed.AbsoluteUri
}
function Get-SourceChecksum([string]$ManifestUrl, [string]$ArchiveName) {
  $Manifest = Join-Path $env:TEMP ("trinaxai-checksums-" + [guid]::NewGuid().ToString("N"))
  try {
    if (-not (Invoke-DownloadFile $ManifestUrl $Manifest)) { throw (T "Could not download release checksums." "No se pudieron descargar las sumas de comprobación de la versión.") }
    $Line = Get-Content -LiteralPath $Manifest | Where-Object {
      $Fields = $_ -split '\s+'
      $Fields.Count -ge 2 -and (($Fields[1] -replace '^\*', '') -eq $ArchiveName)
    } | Select-Object -First 1
    if (-not $Line) { throw (T "Release checksum is missing for $ArchiveName." "Falta la suma de comprobación de la versión para $ArchiveName.") }
    $Hash = ($Line -split '\s+')[0]
    if ($Hash -notmatch '^[0-9a-fA-F]{64}$') { throw (T "Release checksum is invalid for $ArchiveName." "La suma de comprobación de la versión no es válida para $ArchiveName.") }
    return $Hash.ToLowerInvariant()
  } finally {
    Remove-Item -LiteralPath $Manifest -Force -ErrorAction SilentlyContinue
  }
}
function Test-ZipArchiveEntries([string]$ArchivePath) {
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $Zip = [IO.Compression.ZipFile]::OpenRead($ArchivePath)
  $Root = $null
  $TotalBytes = 0L
  try {
    foreach ($Entry in $Zip.Entries) {
      $Name = $Entry.FullName.Replace('\', '/')
      if ([string]::IsNullOrWhiteSpace($Name) -or $Name.StartsWith('/') -or $Name -match '^[A-Za-z]:' -or $Name -match '(^|/)\.\.(/|$)' -or $Name -match '[\x00-\x1F]') {
        throw (T "Unsafe ZIP archive entry: $Name" "Entrada insegura en el archivo ZIP: $Name")
      }
      $Parts = $Name.Split('/') | Where-Object { $_ }
      if ($Parts.Count -eq 0) { continue }
      if (-not $Root) { $Root = $Parts[0] }
      if ($Parts[0] -ne $Root) { throw (T "ZIP archive contains multiple roots." "El archivo ZIP contiene varias raíces.") }
      if (-not $Name.EndsWith('/')) {
        $TotalBytes += [int64]$Entry.Length
        if ($TotalBytes -gt 2GB) { throw (T "ZIP archive is too large." "El archivo ZIP es demasiado grande.") }
      }
    }
    if (-not $Root -or -not ($Zip.Entries | Where-Object { $_.FullName -eq "$Root/pyproject.toml" })) {
      throw (T "ZIP archive does not contain a TrinaxAI source root." "El archivo ZIP no contiene una raíz de código fuente de TrinaxAI.")
    }
    return $Root
  } finally {
    $Zip.Dispose()
  }
}
function Install-RemoteRepository([string]$Target) {
  $TempRoot = Join-Path $env:TEMP ("trinaxai-" + [guid]::NewGuid().ToString("N"))
  $Archive = Join-Path $TempRoot $DefaultSourceArchiveName
  $RequestedSourceUrl = $DefaultSourceArchiveUrl
  if ($env:TRINAXAI_SOURCE_URL) { $RequestedSourceUrl = $env:TRINAXAI_SOURCE_URL }
  if ($SourceUrl) { $RequestedSourceUrl = $SourceUrl }
  $SourceArchiveUrl = Get-ValidatedRemoteArchiveUrl $RequestedSourceUrl
  $ExpectedChecksum = if ($SourceSha256) { $SourceSha256 } elseif ($env:TRINAXAI_SOURCE_SHA256) { $env:TRINAXAI_SOURCE_SHA256 } else { $null }
  if ($ExpectedChecksum) { $ExpectedChecksum = $ExpectedChecksum.Trim() }
  if (-not $ExpectedChecksum -and $RequestedSourceUrl -ne $DefaultSourceArchiveUrl) {
    throw (T "TRINAXAI_SOURCE_URL or -SourceUrl requires a matching SHA-256 checksum." "TRINAXAI_SOURCE_URL o -SourceUrl requieren una suma de comprobación SHA-256 coincidente.")
  }
  if (-not $ExpectedChecksum -and $ReleaseVersion) {
    $ExpectedChecksum = Get-SourceChecksum "https://github.com/TrinaxCode/TrinaxAI/releases/download/v$ReleaseVersion/SHA256SUMS" $DefaultSourceArchiveName
  }
  if ($ExpectedChecksum -and $ExpectedChecksum -notmatch '^[0-9a-fA-F]{64}$') { throw (T "Source archive checksum must be a SHA-256 digest." "La suma de comprobación del archivo fuente debe ser un resumen SHA-256.") }
  try {
    New-Item -ItemType Directory -Force -Path $TempRoot | Out-Null
    if (-not (Invoke-DownloadFile $SourceArchiveUrl $Archive)) { throw (T "Could not download TrinaxAI source archive." "No se pudo descargar el archivo fuente de TrinaxAI.") }
    if ($ExpectedChecksum) {
      $ActualChecksum = (Get-FileHash -Algorithm SHA256 -LiteralPath $Archive).Hash.ToLowerInvariant()
      if ($ActualChecksum -ne $ExpectedChecksum.ToLowerInvariant()) { throw (T "Source archive checksum mismatch." "La suma de comprobación del archivo fuente no coincide.") }
    }
    $Root = Test-ZipArchiveEntries $Archive
    $Extracted = Join-Path $TempRoot "extracted"
    Expand-Archive -LiteralPath $Archive -DestinationPath $Extracted -Force
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Target) | Out-Null
    Move-Item -LiteralPath (Join-Path $Extracted $Root) -Destination $Target
    "Managed by the TrinaxAI installer." | Set-Content -Encoding UTF8 (Join-Path $Target ".trinaxai-managed")
  } finally {
    Remove-Item -LiteralPath $TempRoot -Recurse -Force -ErrorAction SilentlyContinue
  }
}
function Merge-EnvFileDefaults([string]$Path, [string[]]$Defaults) {
  $Existing = @()
  if (Test-Path -LiteralPath $Path -PathType Leaf) {
    $Item = Get-Item -LiteralPath $Path
    if (($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw (T "Refusing to follow a symbolic-link .env file." "Se rechaza seguir un archivo .env que sea un enlace simbólico.") }
    $Existing = @(Get-Content -LiteralPath $Path)
  }
  $Keys = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
  foreach ($Line in $Existing) {
    if ($Line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=') { [void]$Keys.Add($Matches[1]) }
  }
  $Merged = [Collections.Generic.List[string]]::new()
  $Existing | ForEach-Object { [void]$Merged.Add($_) }
  foreach ($Default in $Defaults) {
    if ($Default -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=') {
      if ($Keys.Add($Matches[1])) { [void]$Merged.Add($Default) }
    } else {
      [void]$Merged.Add($Default)
    }
  }
  $Merged | Set-Content -Encoding UTF8 -LiteralPath $Path
}
function Test-OllamaInstallerSignature($InstallerPath) {
  try {
    $Signature = Get-AuthenticodeSignature -FilePath $InstallerPath
    if ($Signature.Status -ne "Valid") {
      Write-Warn (T "Ollama installer signature is not valid: $($Signature.Status)" "La firma del instalador de Ollama no es válida: $($Signature.Status)")
      return $false
    }
    if ($Signature.SignerCertificate.Subject -notmatch "(^|, )O=Ollama Inc\.(,|$)") {
      Write-Warn (T "Ollama installer signer was not expected: $($Signature.SignerCertificate.Subject)" "El firmante del instalador de Ollama no es el esperado: $($Signature.SignerCertificate.Subject)")
      return $false
    }
    return $true
  } catch {
    Write-Warn ((T "Could not verify Ollama installer signature" "No se pudo verificar la firma del instalador de Ollama") + ": $($_.Exception.Message)")
    return $false
  }
}
function Install-OllamaOfficial {
  if (Get-OllamaCommand) { return $true }

  $TempDir = Join-Path $env:TEMP "trinaxai-install"
  Write-Host (T "The official Ollama installer will open automatically." "Se ha abierto el instalador oficial de Ollama.")
  Write-Host (T "  Installing Ollama with the official PowerShell installer..." "  Instalando Ollama con el instalador oficial de PowerShell...")
  try {
    $PowerShellExe = (Get-Command powershell.exe -ErrorAction SilentlyContinue).Source
    if (-not $PowerShellExe) { $PowerShellExe = "powershell.exe" }
    $Command = "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; irm https://ollama.com/install.ps1 | iex"
    & $PowerShellExe -NoProfile -ExecutionPolicy Bypass -Command $Command
    Update-ProcessPath
    if ($LASTEXITCODE -eq 0 -and (Get-OllamaCommand)) {
      return $true
    }
    Write-Warn (T "The official Ollama install command finished but ollama.exe was not found yet." "El comando oficial de instalación de Ollama terminó, pero aún no se encontró ollama.exe.")
  } catch {
    Write-Warn ((T "Official Ollama install command failed" "El comando oficial de instalación de Ollama falló") + ": $($_.Exception.Message)")
  }

  $Installer = Join-Path $TempDir "OllamaSetup.exe"
  Write-Host (T "  Downloading OllamaSetup.exe directly..." "  Descargando OllamaSetup.exe directamente...")
  if (-not (Invoke-DownloadFile "https://ollama.com/download/OllamaSetup.exe" $Installer)) {
    return $false
  }
  if (-not (Test-OllamaInstallerSignature $Installer)) {
    return $false
  }
  try {
    $Args = "/VERYSILENT /NORESTART /SUPPRESSMSGBOXES"
    $Proc = Start-Process -FilePath $Installer -ArgumentList $Args -Wait -PassThru
    if ($Proc.ExitCode -ne 0) {
      Write-Warn (T "Ollama installer exited with code $($Proc.ExitCode)." "El instalador de Ollama terminó con el código $($Proc.ExitCode).")
      return $false
    }
    Update-ProcessPath
    return [bool](Get-OllamaCommand)
  } catch {
    Write-Warn ((T "Could not run Ollama installer automatically" "No se pudo ejecutar automáticamente el instalador de Ollama") + ": $($_.Exception.Message)")
    return $false
  }
}
function Require-Ollama {
  if (Get-OllamaCommand) {
    Write-Ok (T "Ollama found" "Ollama encontrado")
    return
  }
  if (Install-OllamaOfficial) {
    Write-Ok (T "Ollama installed" "Ollama instalado")
    return
  }
  if (Install-WingetPackage "Ollama.Ollama" "ollama") {
    Update-ProcessPath
    if (Get-OllamaCommand) {
      Write-Ok (T "Ollama installed" "Ollama instalado")
      return
    }
  }
  Write-Warn (T "Ollama was not found and could not be installed automatically." "No se encontró Ollama y no se pudo instalar automáticamente.")
  Write-Warn (T "Check your internet connection and re-run install.ps1. Recommended command: irm https://ollama.com/install.ps1 | iex" "Comprueba tu conexión a Internet y vuelve a ejecutar install.ps1. Comando recomendado: irm https://ollama.com/install.ps1 | iex")
  exit 1
}
function Require-Command($Command, $WingetId, $InstallName, $ManualUrl) {
  if (Test-Cmd $Command) {
    Write-Ok (T "$InstallName found" "$InstallName encontrado")
    return
  }
  if (Install-WingetPackage $WingetId $Command) {
    if (Test-Cmd $Command) {
      Write-Ok (T "$InstallName installed" "$InstallName instalado")
      return
    }
  }
  Write-Warn (T "$InstallName was not found and could not be installed automatically." "No se encontró $InstallName y no se pudo instalar automáticamente.")
  Write-Warn (T "Install it manually from $ManualUrl, reopen PowerShell, and re-run install.ps1." "Instálalo manualmente desde $ManualUrl, vuelve a abrir PowerShell y ejecuta install.ps1 de nuevo.")
  exit 1
}
function Add-UserPath($PathToAdd) {
  if ([string]::IsNullOrWhiteSpace($PathToAdd) -or -not (Test-Path $PathToAdd)) { return }
  $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
  $Parts = @()
  if (-not [string]::IsNullOrWhiteSpace($UserPath)) {
    $Parts = $UserPath.Split(";") | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
  }
  if ($Parts -notcontains $PathToAdd) {
    $Next = (@($Parts) + $PathToAdd) -join ";"
    [Environment]::SetEnvironmentVariable("Path", $Next, "User")
  }
  if (($env:Path.Split(";") | Where-Object { $_ -eq $PathToAdd }).Count -eq 0) {
    $env:Path = "$env:Path;$PathToAdd"
  }
}
function Get-OpenSslCommand {
  $Candidates = @("openssl")
  foreach ($Candidate in $Candidates) {
    if ($Candidate -and (Test-Cmd $Candidate)) { return $Candidate }
  }
  return $null
}
function Test-OllamaReady {
  try {
    Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 3 | Out-Null
    return $true
  } catch {
    return $false
  }
}
function Ensure-OllamaRunning {
  $OllamaExe = Get-OllamaCommand
  if (-not $OllamaExe) { return $false }
  if (Test-OllamaReady) { return $true }
  Write-Host (T "  Starting Ollama..." "  Iniciando Ollama...")
  try {
    Start-Process -FilePath $OllamaExe -ArgumentList "serve" -WindowStyle Hidden | Out-Null
  } catch {
    return $false
  }
  for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Seconds 1
    if (Test-OllamaReady) { return $true }
  }
  return $false
}
function Test-OllamaModel([string]$OllamaExe, [string]$Model) {
  try {
    $Rows = @(& $OllamaExe list 2>$null)
    if ($LASTEXITCODE -ne 0) { return $false }
    $Pattern = "^\s*$([regex]::Escape($Model))(\s|$)"
    return [bool]($Rows | Where-Object { $_ -match $Pattern })
  } catch {
    return $false
  }
}
function Get-EnvFileValue([string]$Key) {
  $Path = Join-Path $Repo ".env"
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return "" }
  foreach ($Line in Get-Content -LiteralPath $Path) {
    if ($Line -match "^\s*$([regex]::Escape($Key))=(.*)$") {
      return $Matches[1].Trim().Trim('"').Trim("'")
    }
  }
  return ""
}
function Add-ConfiguredModel([System.Collections.Generic.List[string]]$List, [string]$Model) {
  if (-not [string]::IsNullOrWhiteSpace($Model) -and -not $List.Contains($Model)) {
    $List.Add($Model) | Out-Null
  }
}
function Get-ConfiguredModels {
  $List = New-Object System.Collections.Generic.List[string]
  Add-ConfiguredModel $List (Get-EnvFileValue "TRINAXAI_MODEL_CODE")
  Add-ConfiguredModel $List (Get-EnvFileValue "TRINAXAI_MODEL_DEEP")
  Add-ConfiguredModel $List (Get-EnvFileValue "TRINAXAI_MODEL_GENERAL")
  Add-ConfiguredModel $List (Get-EnvFileValue "TRINAXAI_MODEL_FAST")
  Add-ConfiguredModel $List (Get-EnvFileValue "TRINAXAI_EMBED")
  if ($List.Count -eq 0) {
    foreach ($Model in @("qwen3.5:2b", "qwen3.5:4b", "qwen3-embedding:0.6b", "qwen3-embedding:4b")) {
      Add-ConfiguredModel $List $Model
    }
  }
  return $List
}
function Invoke-LocalWebRequest([string]$Uri, [string]$Method = "GET", [string]$Body = "", [int]$TimeoutSec = 5) {
  $Params = @{
    Uri = $Uri
    Method = $Method
    UseBasicParsing = $true
    TimeoutSec = $TimeoutSec
    ErrorAction = "Stop"
  }
  if ($Body) {
    $Params.Body = $Body
    $Params.ContentType = "application/json"
  }
  $Command = Get-Command Invoke-WebRequest
  if ($Command.Parameters.ContainsKey("SkipCertificateCheck")) {
    $Params.SkipCertificateCheck = $true
    return Invoke-WebRequest @Params
  }
  $OriginalCallback = [Net.ServicePointManager]::ServerCertificateValidationCallback
  try {
    [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
    return Invoke-WebRequest @Params
  } finally {
    [Net.ServicePointManager]::ServerCertificateValidationCallback = $OriginalCallback
  }
}
function Wait-LocalUrl([int]$Port, [string]$Path = "/") {
  foreach ($Scheme in @("https", "http")) {
    $Uri = "${Scheme}://127.0.0.1:${Port}${Path}"
    for ($i = 0; $i -lt 20; $i++) {
      try {
        Invoke-LocalWebRequest $Uri | Out-Null
        return "${Scheme}://127.0.0.1:${Port}"
      } catch {
        Start-Sleep -Seconds 1
      }
    }
  }
  return ""
}
function Assert-RuntimeReady {
  $RagPortText = if ($env:TRINAXAI_PORT) { $env:TRINAXAI_PORT } else { Get-EnvFileValue "TRINAXAI_PORT" }
  $PwaPortText = if ($env:TRINAXAI_PWA_PORT) { $env:TRINAXAI_PWA_PORT } else { Get-EnvFileValue "TRINAXAI_PWA_PORT" }
  $RagPort = if ($RagPortText) { [int]$RagPortText } else { 3333 }
  $PwaPort = if ($PwaPortText) { [int]$PwaPortText } else { 3334 }
  $RagBase = Wait-LocalUrl $RagPort "/health"
  if (-not $RagBase) { throw (T "TrinaxAI backend is not ready on port $RagPort." "El backend de TrinaxAI no está listo en el puerto $RagPort.") }
  $PwaBase = Wait-LocalUrl $PwaPort
  if (-not $PwaBase) { throw (T "TrinaxAI PWA is not ready on port $PwaPort." "La PWA de TrinaxAI no está lista en el puerto $PwaPort.") }
  if ($NoModels) {
    Write-Ok (T "Backend and PWA are ready (smoke inference skipped because -NoModels was selected)" "El backend y la PWA están listos (se omitió la inferencia de prueba porque se eligió -NoModels)")
    return
  }
  $Body = @{ messages = @(@{ role = "user"; content = "Reply with the single word OK." }); stream = $false; mode = "model"; think = $false } | ConvertTo-Json -Compress
  try {
    $Response = Invoke-LocalWebRequest "$RagBase/v1/chat/completions" "POST" $Body 300
    $Payload = $Response.Content | ConvertFrom-Json
    $Content = $Payload.choices[0].message.content
    if ([string]::IsNullOrWhiteSpace([string]$Content)) { throw (T "empty response" "respuesta vacía") }
  } catch {
    throw ((T "TrinaxAI smoke inference failed" "La inferencia de prueba de TrinaxAI falló") + ": $($_.Exception.Message)")
  }
  Write-Ok (T "Backend, PWA, and smoke inference are ready" "El backend, la PWA y la inferencia de prueba están listos")
}
function Ensure-TrinaxAICertificate($Repo, $LanIp) {
  $CertDir = Join-Path $Repo "chat-pwa\certs"
  New-Item -ItemType Directory -Force -Path $CertDir | Out-Null
  $KeyPath = Join-Path $CertDir "localhost-key.pem"
  $CertPath = Join-Path $CertDir "localhost.pem"
  $CrtPath = Join-Path $CertDir "trinaxai-local.crt"
  $PfxPath = Join-Path $CertDir "trinaxai-local.pfx"
  $Passphrase = "trinaxai-local"
  if ((Test-Path $KeyPath) -and (Test-Path $CertPath) -and (Test-Path $PfxPath)) {
    Write-Ok (T "HTTPS certificate found" "Certificado HTTPS encontrado")
    return
  }
  Write-Host (T "  Creating trusted HTTPS certificate for TrinaxAI..." "  Creando un certificado HTTPS de confianza para TrinaxAI...")
  $OpenSsl = Get-OpenSslCommand
  if ($OpenSsl) {
    try {
      $SanParts = @("DNS:localhost", "DNS:$env:COMPUTERNAME", "DNS:$env:COMPUTERNAME.local", "IP:127.0.0.1")
      if ($LanIp) { $SanParts += "IP:$LanIp" }
      $San = "subjectAltName=$($SanParts -join ',')"
      & $OpenSsl req -x509 -newkey rsa:2048 -sha256 -days 825 -nodes `
        -keyout $KeyPath `
        -out $CertPath `
        -subj "/CN=TrinaxAI Local HTTPS" `
        -addext $San `
        -addext "basicConstraints=critical,CA:FALSE" `
        -addext "keyUsage=critical,digitalSignature,keyEncipherment" `
        -addext "extendedKeyUsage=serverAuth" | Out-Null
      if ($LASTEXITCODE -ne 0) { throw (T "openssl certificate generation failed" "Falló la generación del certificado con openssl") }
      Copy-Item -Force $CertPath $CrtPath
      & $OpenSsl pkcs12 -export -out $PfxPath -inkey $KeyPath -in $CertPath -passout "pass:$Passphrase" | Out-Null
      if ($LASTEXITCODE -ne 0) { throw (T "openssl pfx export failed" "Falló la exportación PFX con openssl") }
      try {
        Import-Certificate -FilePath $CertPath -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
        Write-Ok (T "Trusted HTTPS certificate installed" "Certificado HTTPS de confianza instalado")
      } catch {
        Write-Warn ((T "Certificate generated but could not be trusted automatically" "Se generó el certificado, pero no se pudo establecer la confianza automáticamente") + ": $($_.Exception.Message)")
      }
      return
    } catch {
      Write-Warn ((T "OpenSSL certificate generation failed" "Falló la generación del certificado con OpenSSL") + ": $($_.Exception.Message)")
      Remove-Item -Force -ErrorAction SilentlyContinue $KeyPath, $CertPath, $CrtPath, $PfxPath
    }
  }
  try {
    Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.FriendlyName -eq "TrinaxAI Local HTTPS" } | Remove-Item -ErrorAction SilentlyContinue
    Get-ChildItem Cert:\CurrentUser\Root | Where-Object { $_.FriendlyName -eq "TrinaxAI Local HTTPS" } | Remove-Item -ErrorAction SilentlyContinue
    $San = "2.5.29.17={text}DNS=localhost&DNS=$env:COMPUTERNAME&DNS=$env:COMPUTERNAME.local&IPAddress=127.0.0.1&IPAddress=::1"
    if ($LanIp) { $San = "$San&IPAddress=$LanIp" }
    $Cert = New-SelfSignedCertificate `
      -Subject "CN=TrinaxAI Local HTTPS" `
      -FriendlyName "TrinaxAI Local HTTPS" `
      -CertStoreLocation "Cert:\CurrentUser\My" `
      -KeyAlgorithm RSA `
      -KeyLength 2048 `
      -HashAlgorithm SHA256 `
      -KeyExportPolicy Exportable `
      -NotAfter (Get-Date).AddYears(5) `
      -TextExtension @($San)
    $RootStore = New-Object System.Security.Cryptography.X509Certificates.X509Store("Root", "CurrentUser")
    $RootStore.Open("ReadWrite")
    $RootStore.Add($Cert)
    $RootStore.Close()
    $SecurePass = ConvertTo-SecureString -String $Passphrase -Force -AsPlainText
    Export-PfxCertificate -Cert $Cert -FilePath $PfxPath -Password $SecurePass | Out-Null
    Write-Ok (T "Trusted HTTPS certificate installed for frontend" "Certificado HTTPS de confianza instalado para el frontend")
    Write-Warn (T "PEM files were not generated. RAG API will use HTTP behind the local PWA proxy." "No se generaron archivos PEM. La API RAG usará HTTP detrás del proxy PWA local.")
  } catch {
    Write-Warn ((T "Could not create a trusted HTTPS certificate automatically" "No se pudo crear automáticamente un certificado HTTPS de confianza") + ": $($_.Exception.Message)")
    Write-Warn (T "TrinaxAI will still run, but your browser may show 'Not secure' until you trust a local certificate." "TrinaxAI seguirá funcionando, pero el navegador puede mostrar 'No seguro' hasta que confíes en un certificado local.")
  }
}
function Sync-RagTransportFromCertificate($Repo) {
  $EnvPath = Join-Path $Repo ".env"
  $KeyPath = Join-Path $Repo "chat-pwa\certs\localhost-key.pem"
  $CertPath = Join-Path $Repo "chat-pwa\certs\localhost.pem"
  if ((Test-Path $KeyPath) -and (Test-Path $CertPath)) {
    Set-EnvFileValue $EnvPath "TRINAXAI_RAG_HTTPS" "1"
    Set-EnvFileValue $EnvPath "TRINAXAI_RAG_TARGET" "https://127.0.0.1:3333"
    Set-EnvFileValue $EnvPath "VITE_TRINAXAI_RAG_TARGET" "https://127.0.0.1:3333"
    Set-EnvFileValue $EnvPath "TRINAXAI_HEALTH_URL" "https://localhost:3333"
    Write-Ok (T "RAG API configured for HTTPS" "API RAG configurada para HTTPS")
  } else {
    Set-EnvFileValue $EnvPath "TRINAXAI_RAG_HTTPS" "0"
    Set-EnvFileValue $EnvPath "TRINAXAI_RAG_TARGET" "http://127.0.0.1:3333"
    Set-EnvFileValue $EnvPath "VITE_TRINAXAI_RAG_TARGET" "http://127.0.0.1:3333"
    Set-EnvFileValue $EnvPath "TRINAXAI_HEALTH_URL" "http://localhost:3333"
    Write-Warn (T "RAG API configured for HTTP because PEM certificate files are unavailable." "API RAG configurada para HTTP porque no hay archivos de certificado PEM disponibles.")
  }
}
function Enable-TrinaxAIFirewallRules {
  if (-not (Get-Command New-NetFirewallRule -ErrorAction SilentlyContinue)) {
    Write-Warn (T "Windows Firewall cmdlets not available; skipping firewall rules." "Los cmdlets del Firewall de Windows no están disponibles; se omitirán las reglas del firewall.")
    return
  }
  if (-not (Test-IsAdmin)) {
    Write-Warn (T "Not running as Administrator. If LAN IP does not open, allow TCP 3333 and 3334 on Private networks." "No se está ejecutando como administrador. Si la IP LAN no se abre, permite TCP 3333 y 3334 en redes privadas.")
    return
  }
  $Rules = @(
    @{ Name = "TrinaxAI RAG API"; Port = "3333" },
    @{ Name = "TrinaxAI PWA"; Port = "3334" }
  )
  foreach ($Rule in $Rules) {
    try {
      $Existing = Get-NetFirewallRule -DisplayName $Rule.Name -ErrorAction SilentlyContinue
      if (-not $Existing) {
        New-NetFirewallRule -DisplayName $Rule.Name -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Rule.Port -Profile Private | Out-Null
      }
    } catch {
      Write-Warn ((T "Could not configure firewall rule $($Rule.Name)" "No se pudo configurar la regla del firewall $($Rule.Name)") + ": $($_.Exception.Message)")
    }
  }
  Write-Ok (T "Windows Firewall rules configured for Private networks" "Reglas del Firewall de Windows configuradas para redes privadas")
}

Write-Host ""
Write-Host "==========================================" -ForegroundColor Blue
Write-Host (T " TrinaxAI - Local AI Assistant for Windows " " TrinaxAI - Asistente de IA local para Windows ") -ForegroundColor Blue
Write-Host "==========================================" -ForegroundColor Blue
Write-Host (T " Privacy: local-first. Inference and data stay on this machine unless you enable a remote service; downloads use the network." " Privacidad: local primero. La inferencia y los datos permanecen en este equipo salvo que actives un servicio remoto; las descargas usan la red.") -ForegroundColor Cyan

$ScriptPath = $MyInvocation.MyCommand.Path
$LocalRepo = if ($ScriptPath) { Split-Path -Parent $ScriptPath } else { "" }
$InstallDirWasProvided = -not [string]::IsNullOrWhiteSpace($InstallDir)
if (-not $NoVoice -and $env:TRINAXAI_INSTALL_VOICE -eq "0") { $NoVoice = $true }
$LocalAppData = $env:LOCALAPPDATA
if (-not $LocalAppData) { $LocalAppData = [Environment]::GetFolderPath("LocalApplicationData") }
if (-not $LocalAppData) { $LocalAppData = [IO.Path]::GetTempPath() }
if (-not $InstallDir) { $InstallDir = Join-Path $LocalAppData "TrinaxAI" }

if ($DryRun) {
  Write-Host (T "DRY-RUN: nothing will be downloaded, installed, or changed." "SIMULACIÓN: no se descargará, instalará ni modificará nada.") -ForegroundColor Yellow
  Write-Host (T "Would use installation directory:" "Se usaría el directorio de instalación:") $InstallDir
  Write-Host ""
  Write-Host (T "Open TrinaxAI at" "Enlaces de acceso") -ForegroundColor Cyan
  Write-Host (T "  Localhost:       https://localhost:3334" "  Localhost:       https://localhost:3334")
  if ($LanAccess) {
    Write-Host (T "  LAN:             https://[YOUR-LAN-IP]:3334" "  LAN / Red local: https://[TU-IP-LAN]:3334")
  } else {
    Write-Host (T "  LAN:             This computer only. To allow other devices later, run: trinaxai network refresh" "  LAN / Red local: Solo este equipo. Para permitir otros dispositivos más tarde, ejecuta: trinaxai network refresh")
  }
  Write-Host (T "  RAG health:      https://localhost:3333/health" "  Salud de RAG:    https://localhost:3333/health")
  Write-Ok (T "Dry-run finished; no changes were made" "Simulación terminada; no se hicieron cambios")
  exit 0
}

$LocalRepoIsTarget = $false
if ($LocalRepo -and $InstallDirWasProvided) {
  $LocalRepoIsTarget = ([IO.Path]::GetFullPath($LocalRepo) -eq [IO.Path]::GetFullPath($InstallDir))
}

$UsesLocalRepo = [bool]($LocalRepo -and (Test-Path (Join-Path $LocalRepo "pyproject.toml")) -and -not ($InstallDirWasProvided -and -not $LocalRepoIsTarget))
$PlanDir = if ($UsesLocalRepo) { $LocalRepo } else { [IO.Path]::GetFullPath($InstallDir) }
$NeedsSourceDownload = (-not $UsesLocalRepo) -and -not (Test-Path (Join-Path $PlanDir "pyproject.toml"))

function Get-FreeDiskGb([string]$Path) {
  try {
    $Probe = $Path
    while ($Probe -and -not (Test-Path -LiteralPath $Probe)) { $Probe = Split-Path -Parent $Probe }
    if (-not $Probe) { return 0 }
    $Drive = (Get-Item -LiteralPath $Probe).PSDrive
    if ($null -eq $Drive -or $null -eq $Drive.Free) { return 0 }
    return [int][math]::Floor($Drive.Free / 1GB)
  } catch { return 0 }
}
function Test-GitHubReachable {
  try {
    Invoke-WebRequest -Uri "https://github.com" -Method Head -UseBasicParsing -TimeoutSec 15 | Out-Null
    return $true
  } catch {
    # Any HTTP answer, even an error status, proves the connection works.
    return [bool]$_.Exception.Response
  }
}
function Write-YesNo([bool]$Value) { if ($Value) { return (T "Yes" "Sí") }; return "No" }

if (-not $PreferencesCollected) {
  Write-Step (T "Preflight checks" "Comprobaciones previas")
  $FreeGb = Get-FreeDiskGb $PlanDir
  Write-Host (T "  Free disk space: $FreeGb GB" "  Espacio libre en disco: $FreeGb GB")
  if ($FreeGb -gt 0 -and $FreeGb -lt 3) {
    Write-Warn (T "Not enough free disk space at $($PlanDir): $FreeGb GB" "No hay espacio libre suficiente en el disco en $($PlanDir): $FreeGb GB")
    Write-Warn (T "At least 3 GB are needed for the application; models need 6 GB to 50 GB more depending on your profile." "Se necesitan al menos 3 GB para la aplicación; los modelos necesitan entre 6 y 50 GB más según tu perfil.")
    Write-Warn (T "Free some space or choose another location with -InstallDir PATH." "Libera espacio o elige otra ubicación con -InstallDir RUTA.")
    exit 1
  }
  if (Test-GitHubReachable) {
    Write-Ok (T "Internet connection to GitHub works" "La conexión a Internet con GitHub funciona")
  } elseif ($NeedsSourceDownload) {
    Write-Warn (T "Cannot reach github.com. Check your internet connection or proxy settings and run the installer again." "No se puede conectar con github.com. Revisa tu conexión a Internet o tu proxy y ejecuta el instalador de nuevo.")
    exit 1
  } else {
    Write-Warn (T "Cannot reach github.com; continuing because the source is already on this computer." "No se puede conectar con github.com; se continúa porque el código ya está en este equipo.")
  }

  if (-not $NonInteractive) {
    Write-Step (T "Your choices" "Tus elecciones")
    Write-Host (T "  Answer a few questions now; the rest of the installation runs on its own." "  Responde unas preguntas ahora; el resto de la instalación se hace sola.") -ForegroundColor Cyan
    if (-not $NoModels) {
      Write-Host (T "  Models are large (several GB); your hardware profile decides which ones." "  Los modelos son grandes (varios GB); tu perfil de hardware decide cuáles.") -ForegroundColor Cyan
      if (-not (Read-YesNo (T "Download the configured Ollama models now? Choose N to defer model downloads." "¿Descargar ahora los modelos Ollama configurados? Elige N para dejar las descargas para después.") $true)) { $NoModels = $true }
    }
    if (-not $NoStart) {
      if (-not (Read-YesNo (T "Start TrinaxAI now after install?" "¿Iniciar TrinaxAI ahora al terminar?") $true)) { $NoStart = $true }
    }
    if (-not $NoStart -and -not $NoAutostart) {
      Write-Host (T "  You can change this later in the PWA Settings page." "  Puedes cambiarlo después en la página Configuración de la PWA.") -ForegroundColor Cyan
      if (-not (Read-YesNo (T "Start TrinaxAI automatically when Windows starts?" "¿Iniciar TrinaxAI automáticamente al iniciar Windows?") $true)) { $NoAutostart = $true }
    }
    if (-not $LanAccess -and -not $NoLanAccess) {
      Write-Host (T "  Host administration always stays on this computer, whatever you choose." "  La administración del equipo siempre queda en este equipo, elijas lo que elijas.") -ForegroundColor Cyan
      if (Read-YesNo (T "Allow other devices on your home or local network to open TrinaxAI? Each device must be paired with a one-time code. Choose N to keep TrinaxAI on this computer only." "¿Permitir que otros dispositivos de tu red doméstica o local abran TrinaxAI? Cada dispositivo debe emparejarse con un código de un solo uso. Elige N para usar TrinaxAI solo en este equipo.") $false) { $LanAccess = $true } else { $NoLanAccess = $true }
    }
    if (-not $NoAutoUpdate) {
      if (-not (Read-YesNo (T "Check for TrinaxAI updates every week? It only checks; it never installs anything without you." "¿Comprobar cada semana si hay actualizaciones de TrinaxAI? Solo comprueba; nunca instala nada sin ti.") $true)) { $NoAutoUpdate = $true }
    }
  }

  Write-Step (T "Installation plan" "Plan de instalación")
  Write-Host ("  " + (T "Location" "Ubicación") + ": $PlanDir")
  Write-Host ("  " + (T "Language" "Idioma") + ": " + $(if ($Language -eq 'es') { "Español" } else { "English" }))
  Write-Host ("  " + (T "Download models now" "Descargar modelos ahora") + ": " + (Write-YesNo (-not $NoModels)))
  Write-Host ("  " + (T "Start TrinaxAI when finished" "Iniciar TrinaxAI al terminar") + ": " + (Write-YesNo (-not $NoStart)))
  Write-Host ("  " + (T "Start with your computer" "Iniciar con tu equipo") + ": " + (Write-YesNo ((-not $NoStart) -and (-not $NoAutostart))))
  Write-Host ("  " + (T "Weekly update check" "Comprobación semanal de actualizaciones") + ": " + (Write-YesNo (-not $NoAutoUpdate)))
  Write-Host ("  " + (T "Install voice (speech-to-text, call mode)" "Instalar voz (dictado y modo llamada)") + ": " + (Write-YesNo (-not $NoVoice)))
  Write-Host ("  " + (T "Access from other devices" "Acceso desde otros dispositivos") + ": " + (Write-YesNo ([bool]$LanAccess)))
  Write-Host ""
  if (-not $NonInteractive) {
    if (-not (Read-YesNo (T "Continue with this installation?" "¿Continuar con esta instalación?") $true)) {
      Write-Warn (T "Cancelled. Nothing was changed." "Cancelado. No se cambió nada.")
      exit 0
    }
  }
  $PreferencesCollected = $true
}

# Support the remote flow after downloading the script to a local file. Verify
# the exact release asset before executing it:
#   $version = "1.5.2"; $base = "https://github.com/TrinaxCode/TrinaxAI/releases/download/v$version"
#   $p = Join-Path $env:TEMP "TrinaxAI-$version-installer.ps1"; $m = Join-Path $env:TEMP "TrinaxAI-$version-SHA256SUMS"
#   Invoke-WebRequest -Uri "$base/TrinaxAI-$version-installer.ps1" -OutFile $p; Invoke-WebRequest -Uri "$base/SHA256SUMS" -OutFile $m
#   $line = Get-Content -LiteralPath $m | Where-Object { $fields = $_ -split '\s+'; $fields.Count -ge 2 -and (($fields[1] -replace '^\*', '') -eq "TrinaxAI-$version-installer.ps1") } | Select-Object -First 1; $expected = if ($line) { ($line -split '\s+')[0] } else { "" }
#   $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash; if ($expected -notmatch '^[0-9a-fA-F]{64}$' -or $actual -ine $expected) { throw "Installer SHA-256 verification failed." }
#   Get-Content $p; & $p
if (
  -not $LocalRepo -or
  -not (Test-Path (Join-Path $LocalRepo "pyproject.toml")) -or
  ($InstallDirWasProvided -and -not $LocalRepoIsTarget)
) {
  $Repo = [IO.Path]::GetFullPath($InstallDir)
  if ((Test-Path $Repo) -and -not (Test-Path (Join-Path $Repo "pyproject.toml"))) {
    throw (T "Install directory exists but is not a TrinaxAI installation: $Repo" "El directorio de instalación ya existe, pero no es una instalación de TrinaxAI: $Repo")
  }
  if (-not (Test-Path (Join-Path $Repo "pyproject.toml"))) {
    Write-Step (T "0/6 Download TrinaxAI" "0/6 Descargar TrinaxAI")
    Install-RemoteRepository -Target $Repo
  }
  $Forward = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Repo "install.ps1"), "-InstallDir", $Repo)
  if ($Interactive) { $Forward += "-Interactive" }
  if ($NonInteractive) { $Forward += "-NonInteractive" }
  if ($NoModels) { $Forward += "-NoModels" }
  if ($NoVision) { $Forward += "-NoVision" }
  if ($NoVoice) { $Forward += "-NoVoice" }
  if ($NoAutostart) { $Forward += "-NoAutostart" }
  if ($NoAutoUpdate) { $Forward += "-NoAutoUpdate" }
  if ($NoStart) { $Forward += "-NoStart" }
  if ($LanAccess) { $Forward += "-LanAccess" }
  if ($NoLanAccess) { $Forward += "-NoLanAccess" }
  if ($SourceUrl) { $Forward += @("-SourceUrl", $SourceUrl) }
  if ($SourceSha256) { $Forward += @("-SourceSha256", $SourceSha256) }
  if ($Profile) { $Forward += @("-Profile", $Profile) }
  if ($Language) { $Forward += @("-Language", $Language) }
  if ($PreferencesCollected) { $Forward += "-PreferencesCollected" }
  $PowerShellHost = try { (Get-Process -Id $PID).Path } catch { "powershell.exe" }
  & $PowerShellHost @Forward
  exit $LASTEXITCODE
}

$Repo = $LocalRepo
Set-Location $Repo

Write-Step (T "1/6 Dependencies" "1/6 Dependencias")
Update-ProcessPath
if (Test-Cmd winget) {
  $PythonCommand = Get-PythonCommand
  if ($null -eq $PythonCommand) {
    Write-Host (T "  Installing Python.Python.3.12 with winget..." "  Instalando Python.Python.3.12 con winget...")
    winget install --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
      Write-Warn (T "winget could not install Python automatically." "winget no pudo instalar Python automáticamente.")
      Write-Warn (T "Install Python 3.12 from https://python.org, reopen PowerShell, and re-run install.ps1." "Instala Python 3.12 desde https://python.org, vuelve a abrir PowerShell y ejecuta install.ps1 de nuevo.")
      exit 1
    }
    Update-ProcessPath
    $PythonCommand = Get-PythonCommand
  }
} else {
  Write-Warn (T "winget was not found. Automatic dependency installation is not available on this Windows image." "No se encontró winget. La instalación automática de dependencias no está disponible en esta imagen de Windows.")
  $PythonCommand = Get-PythonCommand
}
if ($null -eq $PythonCommand) {
  Write-Warn (T "Python 3.10+ was not found or only the Microsoft Store alias is available." "No se encontró Python 3.10+ o solo está disponible el alias de Microsoft Store.")
  Write-Warn (T "Install Python from winget/python.org, reopen PowerShell, and re-run install.ps1." "Instala Python desde winget/python.org, vuelve a abrir PowerShell y ejecuta install.ps1 de nuevo.")
  Write-Warn (T "Recommended command:" "Comando recomendado:")
  Write-Warn "  winget install --id Python.Python.3.12 --source winget"
  exit 1
}
$PythonExe = Invoke-Python -PythonCommand $PythonCommand -PythonArgs @("-c", "import sys; print(sys.executable)")
Write-Ok (T "Python found: $($PythonExe | Select-Object -First 1)" "Python encontrado: $($PythonExe | Select-Object -First 1)")
Require-Command "node" "OpenJS.NodeJS.LTS" "Node.js" "https://nodejs.org"
$NodeMajor = [int](& node -p "process.versions.node.split('.')[0]")
if ($NodeMajor -lt 22) {
  Write-Warn (T "Node.js 22 or newer is required. Install an active Node.js LTS release and re-run the script." "Se requiere Node.js 22 o posterior. Instala una versión LTS activa de Node.js y ejecuta el script de nuevo.")
  exit 1
}
Require-Ollama

$Hardware = Get-HardwareRecommendations -PythonCommand $PythonCommand -RequestedProfile ""
$RamGb = [int]$Hardware.ram_gb
$AutoProfile = [string]$Hardware.detected_profile
if (-not $Profile) { $Profile = if ($env:TRINAXAI_PROFILE) { $env:TRINAXAI_PROFILE } else { $AutoProfile } }
$Profile = Normalize-Profile $Profile $AutoProfile

Write-Step (T "1/6 Hardware profile" "1/6 Perfil de hardware")
Write-Host (T "  Detected RAM: $RamGb GB" "  RAM detectada: $RamGb GB") -ForegroundColor Cyan
Write-Host (T "  Recommended profile: $AutoProfile" "  Perfil recomendado: $AutoProfile") -ForegroundColor Green
Write-Host ""
$Mode = ""
if (-not $NonInteractive) { $Mode = Read-Host (T "Setup mode: Normal recommended or Advanced manual? [N/a]" "Modo de configuración: ¿Normal recomendado o Avanzado manual? [N/a]") }
if ((-not $NonInteractive) -and $Mode -match "^[Aa]") {
  Write-Host (T "  1) 16gb    Balanced default (about 16GB RAM)" "  1) 16gb    Equilibrado (aprox. 16 GB de RAM)")
  Write-Host (T "  2) 32gb    More RAM or a capable GPU" "  2) 32gb    Más RAM o una GPU capaz")
  Write-Host (T "  3) 64gb    64GB+ RAM or powerful GPU" "  3) 64gb    64 GB+ de RAM o GPU potente")
  Write-Host (T "  4) 8gb     Low memory (about 8GB RAM)" "  4) 8gb     Poca memoria (aprox. 8 GB de RAM)")
  $Choice = Read-Host (T "Choose profile [default: $Profile]" "Elige el perfil [por defecto: $Profile]")
  switch ($Choice) {
    "1" { $Profile = "16gb" }
    "medium" { $Profile = "16gb" }
    "2" { $Profile = "32gb" }
    "32gb" { $Profile = "32gb" }
    "high" { $Profile = "32gb" }
    "3" { $Profile = "64gb" }
    "64gb" { $Profile = "64gb" }
    "ultra" { $Profile = "64gb" }
    "4" { $Profile = "8gb" }
    "low" { $Profile = "8gb" }
  }
} else {
  Write-Ok (T "Automatic setup selected: profile=$Profile" "Configuración automática seleccionada: perfil=$Profile")
}

$Hardware = Get-HardwareRecommendations -PythonCommand $PythonCommand -RequestedProfile $Profile
$Profile = [string]$Hardware.profile
$ModelGeneral = [string]$Hardware.general
$ModelCode = [string]$Hardware.code
$ModelDeep = [string]$Hardware.deep
$ModelFast = [string]$Hardware.fast
$EmbedPreset = [string]$Hardware.embed_preset
$EmbedModel = [string]$Hardware.embed
$EmbedDims = [string]$Hardware.embed_dims
$EmbedBatch = [string]$Hardware.embed_batch
$EmbedKeepAlive = [string]$Hardware.embed_keep_alive
$VisionModel = $ModelGeneral

Write-Host ""
Write-Host (T "Model roles TrinaxAI needs:" "Roles de modelo que TrinaxAI necesita:") -ForegroundColor Cyan
Write-Host (T "  General chat: conversation and everyday questions" "  Chat general: conversación y preguntas cotidianas")
Write-Host (T "  Code/deep: code, reasoning, refactors, project analysis" "  Código/profundo: código, razonamiento, refactorizaciones y análisis de proyectos")
Write-Host (T "  Embeddings: RAG indexing and semantic search" "  Embeddings: indexación RAG y búsqueda semántica")
Write-Host (T "  Vision: image and screenshot analysis" "  Visión: análisis de imágenes y capturas de pantalla")
if (-not $NonInteractive) {
  $ModelMode = Read-Host (T "Use recommended Ollama models, or configure your own? [R/o]" "¿Usar los modelos Ollama recomendados o configurar los tuyos? [R/o]")
  if ($ModelMode -match "^[Oo]") {
    $ModelGeneral = Read-ModelValue (T "General chat model" "Modelo de chat general") $ModelGeneral
    $ModelCode = Read-ModelValue (T "Code model" "Modelo de código") $ModelCode
    $ModelDeep = Read-ModelValue (T "Deep analysis model" "Modelo de análisis profundo") $ModelDeep
    $ModelFast = Read-ModelValue (T "Fast model" "Modelo rápido") $ModelFast
    $EmbedModel = Read-ModelValue (T "Embedding model for RAG" "Modelo de embeddings para RAG") $EmbedModel
    $VisionModel = Read-ModelValue (T "Vision/image model" "Modelo de visión/imágenes") $VisionModel
  }
}

# Use the adapter that owns the default route. The first private address is often a
# WSL, Hyper-V or VPN adapter that no other device can reach.
$LanIp = $null
try {
  $DefaultRoute = Get-NetRoute -DestinationPrefix "0.0.0.0/0" -ErrorAction Stop |
    Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | Select-Object -First 1
  if ($DefaultRoute) {
    $LanIp = (Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $DefaultRoute.InterfaceIndex -ErrorAction Stop |
      Where-Object { $_.IPAddress -match "^(192\.168|10\.|172\.(1[6-9]|2[0-9]|3[0-1]))" } |
      Select-Object -First 1 -ExpandProperty IPAddress)
  }
} catch { $LanIp = $null }
if (-not $LanIp) {
  $LanIp = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -match "^(192\.168|10\.|172\.(1[6-9]|2[0-9]|3[0-1]))" } |
    Select-Object -First 1 -ExpandProperty IPAddress)
}

$EnableLanSystem = 0

$Cors = "https://localhost:3334,http://localhost:3334,https://127.0.0.1:3334,http://127.0.0.1:3334,https://localhost:3335,http://localhost:3335,https://127.0.0.1:3335,http://127.0.0.1:3335"
$Cors += ",https://$($env:COMPUTERNAME).local:3334,http://$($env:COMPUTERNAME).local:3334,https://$($env:COMPUTERNAME).local:3335,http://$($env:COMPUTERNAME).local:3335"
if ($LanIp) { $Cors += ",https://$($LanIp):3334,http://$($LanIp):3334,https://$($LanIp):3335,http://$($LanIp):3335" }

$EnvLines = @(
  "# TrinaxAI generated configuration",
  "TRINAXAI_HOME=`"$Repo`"",
  "TRINAXAI_LANG=$Language",
  "TRINAXAI_PROFILE=$Profile",
  "TRINAXAI_PERFORMANCE_MODE=fast",
  "TRINAXAI_HOST=127.0.0.1",
  "TRINAXAI_PWA_HOST=127.0.0.1",
  "TRINAXAI_PORT=3333",
  "TRINAXAI_HEALTH_URL=https://localhost:3333",
  "TRINAXAI_FRONTEND_URL=https://localhost:3334",
  "TRINAXAI_FRONTEND_MODE=serve",
  "TRINAXAI_CERT_PASSPHRASE=trinaxai-local",
  "TRINAXAI_RAG_HTTPS=1",
  "TRINAXAI_RAG_TARGET=https://127.0.0.1:3333",
  "VITE_TRINAXAI_RAG_TARGET=https://127.0.0.1:3333",
  "OLLAMA_BASE_URL=http://localhost:11434",
  "OLLAMA_HOST=127.0.0.1:11434",
  "TRINAXAI_MODEL_GENERAL=$ModelGeneral",
  "TRINAXAI_MODEL_CODE=$ModelCode",
  "TRINAXAI_MODEL_DEEP=$ModelDeep",
  "TRINAXAI_MODEL_FAST=$ModelFast",
  "TRINAXAI_AUTO_ROUTE=1",
  "TRINAXAI_EMBED_PRESET=$EmbedPreset",
  "TRINAXAI_EMBED=$EmbedModel",
  "TRINAXAI_EMBED_DIMS=$EmbedDims",
  "TRINAXAI_EMBED_BATCH=$EmbedBatch",
  "TRINAXAI_EMBED_KEEP_ALIVE=$EmbedKeepAlive",
  "VITE_TRINAXAI_VISION_MODEL=$VisionModel",
  "TRINAXAI_RERANK=0",
  "TRINAXAI_CORS_ORIGINS=$Cors",
  "TRINAXAI_INDEX_DIR=`"$Repo\local_sources`""
)
if ($Profile -eq "64gb") {
  $EnvLines += @(
    "TRINAXAI_NUM_CTX=16384",
    "TRINAXAI_EMBED_WORKERS=6"
  )
} elseif ($Profile -eq "32gb") {
  $EnvLines += @(
    "TRINAXAI_NUM_CTX=8192",
    "TRINAXAI_EMBED_WORKERS=4"
  )
}
Merge-EnvFileDefaults -Path ".env" -Defaults $EnvLines
# 127.0.0.1 = this computer only; 0.0.0.0 = other devices on the local network can open the PWA.
if ($LanAccess) { Set-EnvFileValue ".env" "TRINAXAI_PWA_HOST" "0.0.0.0" }
elseif ($NoLanAccess) { Set-EnvFileValue ".env" "TRINAXAI_PWA_HOST" "127.0.0.1" }
Set-EnvFileValue ".env" "TRINAXAI_ALLOW_LAN_SYSTEM" "0"
# A reinstall or repair keeps the voice choice of the first installation unless -NoVoice or the environment says otherwise.
if (-not $NoVoice -and -not $env:TRINAXAI_INSTALL_VOICE -and (Get-EnvFileValue "TRINAXAI_INSTALL_VOICE") -eq "0") { $NoVoice = $true }
Set-EnvFileValue ".env" "TRINAXAI_INSTALL_VOICE" $(if ($NoVoice) { "0" } else { "1" })
Write-Ok (T ".env written with profile=$Profile" ".env escrito con el perfil=$Profile")

Ensure-TrinaxAICertificate -Repo $Repo -LanIp $LanIp
Sync-RagTransportFromCertificate -Repo $Repo
Enable-TrinaxAIFirewallRules

$FreeGb = [math]::Round((Get-PSDrive -Name ((Get-Location).Path.Substring(0,1))).Free / 1GB)
if ($FreeGb -lt 12) {
  Write-Warn (T "Only $FreeGb GB free on this drive. Model downloads may fail." "Solo hay $FreeGb GB libres en esta unidad. Las descargas de modelos podrían fallar.")
}

Write-Step (T "3/6 Python environment" "3/6 Entorno de Python")
if (-not (Test-Path ".venv\Scripts\python.exe")) {
  if (Test-Path ".venv") {
    Write-Warn (T "Existing .venv is incomplete. Recreating it." ".venv existente incompleto. Se volverá a crear.")
    Remove-Item -Recurse -Force ".venv"
  }
  Invoke-Python -PythonCommand $PythonCommand -PythonArgs @("-m", "venv", ".venv")
}
if (-not (Test-Path ".venv\Scripts\python.exe")) {
  Write-Warn (T "Could not create .venv\Scripts\python.exe. Reopen PowerShell after Python installation and re-run install.ps1." "No se pudo crear .venv\Scripts\python.exe. Vuelve a abrir PowerShell después de instalar Python y ejecuta install.ps1 de nuevo.")
  exit 1
}
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"
Invoke-NativeChecked $VenvPython @("-m", "pip", "install", "--upgrade", "pip") (T "pip upgrade" "actualización de pip")
$RequirementsFile = if (Test-Path "requirements.lock") { "requirements.lock" } else { "requirements.txt" }
if ($RequirementsFile -eq "requirements.lock") {
  Invoke-NativeChecked $VenvPython @("-m", "pip", "install", "--require-hashes", "-r", $RequirementsFile) (T "locked Python dependencies" "dependencias de Python bloqueadas")
} else {
  Invoke-NativeChecked $VenvPython @("-m", "pip", "install", "-r", $RequirementsFile) (T "Python dependencies" "dependencias de Python")
}
Invoke-NativeChecked $VenvPython @("-m", "pip", "install", "-e", ".") (T "TrinaxAI editable install" "instalación editable de TrinaxAI")
# Voice (speech-to-text + call mode) is installed by default with hashes; a failure only leaves voice
# unavailable, never the whole installation. The lock is a full closure, hence --no-deps.
if ($NoVoice) {
  Write-Host ("  [>] " + (T "Voice dependencies skipped (-NoVoice). Add them later with: `$env:TRINAXAI_INSTALL_VOICE='1'; trinaxai update" "Dependencias de voz omitidas (-NoVoice). Añádelas más tarde con: `$env:TRINAXAI_INSTALL_VOICE='1'; trinaxai update")) -ForegroundColor Cyan
} elseif (Test-Path "requirements-voice.lock") {
  & $VenvPython @("-m", "pip", "install", "--require-hashes", "--no-deps", "-r", "requirements-voice.lock")
  if ($LASTEXITCODE -eq 0) {
    Write-Ok (T "Voice dependencies installed (speech-to-text and call mode)" "Dependencias de voz instaladas (dictado y modo llamada)")
  } else {
    Write-Warn (T "Voice dependencies could not be installed; text chat still works. Retry with: trinaxai update (trinaxai doctor shows the voice status)" "No se pudieron instalar las dependencias de voz; el chat de texto sigue funcionando. Reintenta con: trinaxai update (trinaxai doctor muestra el estado de la voz)")
  }
}
$VenvScripts = Join-Path $Repo ".venv\Scripts"
Add-UserPath $VenvScripts
Write-Ok (T "Python packages installed" "Paquetes de Python instalados")
Write-Ok (T "TrinaxAI CLI installed: .\.venv\Scripts\trinaxai.exe" "CLI de TrinaxAI instalada: .\.venv\Scripts\trinaxai.exe")
Write-Ok (T "CLI path configured for this user: $VenvScripts" "Ruta de la CLI configurada para este usuario: $VenvScripts")

Write-Step (T "4/6 PWA frontend" "4/6 Frontend PWA")
if (-not (Test-Path "chat-pwa\package.json") -or -not (Test-Path "chat-pwa\package-lock.json")) {
  throw (T "chat-pwa/package.json and package-lock.json are required for the PWA." "La PWA requiere chat-pwa/package.json y package-lock.json.")
}
if (-not (Test-Cmd npm)) { throw (T "npm is required to build the PWA." "Se requiere npm para compilar la PWA.") }
Push-Location "chat-pwa"
try {
  Invoke-NativeChecked "npm" @("ci") (T "npm ci" "npm ci")
  Invoke-NativeChecked "npm" @("run", "build") (T "npm run build" "npm run build")
} finally {
  Pop-Location
}
if (-not (Test-Path "chat-pwa\dist\index.html")) { throw (T "PWA build completed without chat-pwa/dist/index.html." "La compilación de la PWA terminó sin chat-pwa/dist/index.html.") }
Write-Ok (T "PWA ready" "PWA lista")

Write-Step (T "5/6 AI models" "5/6 Modelos de IA")
$Models = @(Get-ConfiguredModels)
Write-Host "  $(T 'General chat' 'Chat general'): $ModelGeneral"
Write-Host "  $(T 'Code' 'Código'):         $ModelCode"
Write-Host "  $(T 'Deep' 'Profundo'):       $ModelDeep"
Write-Host "  $(T 'Embeddings' 'Embeddings'):   $EmbedModel"
Write-Host "  $(T 'Vision' 'Visión'):       $VisionModel ($(T 'downloads on first image analysis' 'se descarga al analizar la primera imagen'))"
if ((-not $NonInteractive) -and (-not $PreferencesCollected)) {
  $SkipModels = Read-Host (T "Download these configured Ollama models now? Choose N to defer model downloads. [Y/n]" "¿Descargar ahora estos modelos Ollama configurados? Elige N para dejar las descargas para después. [Y/n]")
  if ($SkipModels -match "^[Nn]") {
    $NoModels = $true
    Write-Warn (T "Model downloads skipped; model preparation is deferred." "Se omitieron las descargas de modelos; la preparación de modelos queda pendiente.")
  }
}
if (-not (Ensure-OllamaRunning)) { throw (T "Ollama API is not ready." "La API de Ollama no está lista.") }
$OllamaExe = Get-OllamaCommand
if (-not $OllamaExe) { throw (T "Ollama executable is not available." "El ejecutable de Ollama no está disponible.") }
if (-not $NoModels) {
  foreach ($Model in $Models) {
    Write-Host (T "  Pulling $Model..." "  Descargando $Model...")
    Invoke-NativeChecked $OllamaExe @("pull", $Model) (T "ollama pull $Model" "ollama pull $Model")
  }
} else {
  Write-Warn (T "Model downloads skipped; model preparation is deferred." "Se omitieron las descargas de modelos; la preparación de modelos queda pendiente.")
}
if (-not $NoModels) {
  foreach ($Model in $Models) {
    if (-not (Test-OllamaModel $OllamaExe $Model)) { throw (T "Required Ollama model is not ready: $Model" "El modelo de Ollama requerido no está listo: $Model") }
  }
  Write-Ok (T "Models ready" "Modelos listos")
}
Write-Host (T "  Vision model $VisionModel will download on first image analysis." "  El modelo de visión $VisionModel se descargará al analizar la primera imagen.")

Write-Step (T "6/6 Start" "6/6 Inicio")
if (-not $NoStart) {
  if ($PreferencesCollected -or (Read-YesNo (T "Start TrinaxAI now after install?" "¿Iniciar TrinaxAI ahora al terminar?" ) $true)) {
    Invoke-NativeChecked ".\.venv\Scripts\python.exe" @("service_manager.py", "start", "--base-dir", $Repo) (T "TrinaxAI services" "servicios de TrinaxAI")
    Write-Ok (T "TrinaxAI started" "TrinaxAI iniciado")
    Assert-RuntimeReady
  } else {
    $NoStart = $true
    Write-Warn (T "Start skipped. Run .\.venv\Scripts\trinaxai.exe start when ready." "Se omitió el inicio. Ejecuta .\.venv\Scripts\trinaxai.exe start cuando estés listo.")
  }
}
if (-not $NoStart -and -not $NoAutostart -and -not $PreferencesCollected) {
  if (-not (Read-YesNo (T "Start TrinaxAI automatically when Windows starts?" "¿Iniciar TrinaxAI automáticamente al iniciar Windows?" ) $true)) {
    $NoAutostart = $true
  }
}
if (-not $NoStart -and -not $NoAutostart) {
  Invoke-NativeChecked $VenvPython @("service_manager.py", "enable-autostart", "--base-dir", $Repo) (T "TrinaxAI auto-start" "inicio automático de TrinaxAI")
  Write-Ok (T "Auto-start enabled" "Inicio automático activado")
} elseif ($NoStart) {
  Write-Warn (T "Auto-start skipped because TrinaxAI was not started. Enable it after starting TrinaxAI." "El inicio automático se omitió porque TrinaxAI no se inició. Actívalo después de iniciar TrinaxAI.")
}
if (-not $NoAutoUpdate -and (Test-Path "scripts\auto_update.py")) {
  Write-Host (T "  Enabling safe weekly updates from GitHub..." "  Activando actualizaciones semanales seguras desde GitHub...") -ForegroundColor Cyan
  & ".\.venv\Scripts\python.exe" "scripts\auto_update.py" "enable" "--base-dir" $Repo
  if ($LASTEXITCODE -eq 0) { Write-Ok (T "Automatic updates enabled (weekly)" "Actualizaciones automáticas activadas (semanales)") }
  else { Write-Warn (T "Could not enable the weekly update task." "No se pudo activar la tarea semanal de actualización.") }
}
if ($NoStart) {
  Write-Warn (T "Installation prepared; TrinaxAI is not running." "Instalación preparada; TrinaxAI no está en ejecución.")
  Write-Host (T "Start it with:" "Inícialo con:") -ForegroundColor Cyan
  Write-Host "  trinaxai start"
} else {
  Write-Ok (T "TrinaxAI is ready" "TrinaxAI está listo")
  Write-Host (T "Then open:" "Después abre:") -ForegroundColor Cyan
  Write-Host "  https://localhost:3334"
  if ((Get-EnvFileValue "TRINAXAI_PWA_HOST") -eq "0.0.0.0") {
    if ($LanIp) { Write-Host "  https://$($LanIp):3334" }
    Write-Host (T "Other devices: trust the certificate (trinaxai network), then pair with a one-time code from Settings > Advanced." "Otros dispositivos: confía en el certificado (trinaxai network) y empareja con un código de un solo uso desde Configuración > Avanzado.")
  } else {
    Write-Host (T "This computer only. To allow other devices later, run: trinaxai network refresh" "Solo este equipo. Para permitir otros dispositivos más tarde, ejecuta: trinaxai network refresh")
  }
}
Write-Host (T "CLI:" "CLI:") -ForegroundColor Cyan
Write-Host "  trinaxai"
Write-Host (T "Updates:" "Actualizaciones:") -ForegroundColor Cyan
Write-Host (T "  Automatic check every week" "  Comprobación automática cada semana")
Write-Host ""
Write-Host (T "  Sensitive system administration remains localhost-only." "  La administración sensible del sistema permanece disponible solo en localhost.") -ForegroundColor Yellow
Write-Host ""
