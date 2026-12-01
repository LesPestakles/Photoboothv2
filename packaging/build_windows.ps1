# Construit l'installeur Windows tout-en-un : Photobooth + (option) digiCamControl.
# À lancer sur un PC Windows 10/11 avec Python 3.12 et Inno Setup 6 :
#     powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
# Options : -NoDigiCam (sans embarquer digiCamControl)   -Version 1.2.0   -DigiCamVersion 2.1.7.0
#           -DigiCamUrl <url>  : adresse directe de l'installeur de digiCamControl (ex. un fichier de votre « Release » GitHub)
#           -RequireDigiCam    : échoue si digiCamControl ne peut pas être embarqué (sinon : installeur construit SANS lui)
# NB : SourceForge refuse (403) les serveurs GitHub. Sans -DigiCamUrl, le téléchargement échoue sur GitHub Actions ;
#      l'installeur est alors construit sans digiCamControl, que Photobooth sait télécharger et installer lui-même
#      (Administration > Général > « Télécharger et installer digiCamControl »).
param(
    [string]$Version = "",
    [string]$DigiCamVersion = "2.1.7.0",
    [string]$DigiCamUrl = "",
    [switch]$NoDigiCam,
    [switch]$RequireDigiCam
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not $Version) { $Version = (python -c "from version import __version__ as v; print(v)").Trim() }
if ($Version -notmatch '^\d+(\.\d+){1,3}$') { throw "Numéro de version invalide : '$Version' (attendu : 1.0.0)" }
Write-Host "== Photobooth $Version ==" -ForegroundColor Cyan

Write-Host "== Environnement Python ==" -ForegroundColor Cyan
python -m venv .venv-build
$py = ".\.venv-build\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r requirements.txt pyinstaller
if (-not (Test-Path "packaging\photobooth.ico")) { & $py packaging\make_icon.py }

New-Item -ItemType Directory -Force build | Out-Null
$bundle = @()
if (-not $NoDigiCam) {
    Write-Host "== digiCamControl $DigiCamVersion (installeur officiel, licence MIT) ==" -ForegroundColor Cyan
    $target = "build\digiCamControlsetup.exe"
    $ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    function Test-Installer([string]$path) {
        if (-not (Test-Path $path)) { return $false }
        $b = [System.IO.File]::ReadAllBytes($path)
        return ($b.Length -gt 40MB -and $b[0] -eq 0x4D -and $b[1] -eq 0x5A)          # vrai .exe de taille plausible
    }
    $ok = Test-Installer $target                      # déjà présent (placé à la main dans build\) ?
    if (-not $ok) {
        $urls = @()
        if ($DigiCamUrl) { $urls += $DigiCamUrl }
        if ($env:DIGICAM_URL) { $urls += $env:DIGICAM_URL }
        $urls += "https://downloads.sourceforge.net/project/digicamcontrol/digiCamControlsetup_$DigiCamVersion.exe"
        $urls += "https://sourceforge.net/projects/digicamcontrol/files/digiCamControlsetup_$DigiCamVersion.exe/download"
        foreach ($u in $urls) {
            foreach ($method in @("iwr", "curl")) {
                try {
                    if ($method -eq "iwr") {
                        Invoke-WebRequest -Uri $u -OutFile $target -UserAgent $ua -Headers @{ Referer = "https://sourceforge.net/" } -MaximumRedirection 10
                    } else {
                        curl.exe -L --fail --silent --show-error -A $ua -e "https://sourceforge.net/" -o $target $u
                        if ($LASTEXITCODE -ne 0) { throw "curl code $LASTEXITCODE" }
                    }
                    if (Test-Installer $target) { $ok = $true; break }
                    Write-Warning "Fichier inattendu depuis $u (page web au lieu de l'installeur ?)"
                } catch { Write-Warning "Échec ($method) : $u ($($_.Exception.Message))" }
            }
            if ($ok) { break }
        }
    }
    if ($ok) {
        try { Invoke-WebRequest -Uri "https://raw.githubusercontent.com/dukus/digiCamControl/master/LICENSE" -OutFile "build\digiCamControl-LICENSE.txt" } catch { Write-Warning "Licence de digiCamControl non téléchargée" }
        $bundle = @("/DBundleDigiCam")
    } elseif ($RequireDigiCam) {
        throw "Impossible de télécharger digiCamControl (SourceForge refuse souvent les serveurs GitHub : 403). Fournissez -DigiCamUrl, ou placez l'installeur dans build\digiCamControlsetup.exe."
    } else {
        Write-Warning "digiCamControl n'a pas pu être téléchargé : l'installeur est construit SANS lui. Photobooth le téléchargera et l'installera sur le PC de la borne (Administration > Général > « Télécharger et installer digiCamControl »)."
    }
}

Write-Host "== PyInstaller ==" -ForegroundColor Cyan
& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath build\pyi packaging\photobooth.spec
if ($LASTEXITCODE -ne 0 -or -not (Test-Path "dist\Photobooth\Photobooth.exe")) { throw "PyInstaller a échoué (code $LASTEXITCODE)" }

Write-Host "== Autotest de la version gelée ==" -ForegroundColor Cyan
$env:PHOTOBOOTH_DATA = (Join-Path (Get-Location) "build\selftest-data")
$proc = Start-Process -FilePath "dist\Photobooth\Photobooth.exe" -ArgumentList "--selftest" -Wait -PassThru
if ($proc.ExitCode -ne 0) {
    Get-Content (Join-Path $env:PHOTOBOOTH_DATA "logs\photobooth.log") -Tail 60
    throw "L'autotest de Photobooth.exe a échoué (voir le journal ci-dessus) : installeur NON construit."
}
Remove-Item Env:\PHOTOBOOTH_DATA

Write-Host "== Inno Setup ==" -ForegroundColor Cyan
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 introuvable (jrsoftware.org/isdl.php, ou : choco install innosetup)" }
& $iscc "/DAppVersion=$Version" @bundle packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup a échoué (code $LASTEXITCODE) : voir les lignes « Error on line … » ci-dessus. Installeur NON construit." }
if (-not (Test-Path "dist-installer\Photobooth-Setup-$Version.exe")) { throw "L'installeur attendu est introuvable : dist-installer\Photobooth-Setup-$Version.exe" }

Write-Host ""
Write-Host "Installeur prêt : dist-installer\Photobooth-Setup-$Version.exe" -ForegroundColor Green
