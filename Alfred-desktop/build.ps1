# Compila Alfred per Windows e, con -Installer, crea il setup.
#   .\build.ps1              → build\windows\x64\runner\Release\alfred_desktop.exe
#   .\build.ps1 -Installer   → installer\Output\Alfred-Setup-1.0.0.exe  (serve Inno Setup 6.3+)
param([switch]$Installer)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Prima volta: Flutter genera i file della piattaforma Windows (non tocca lib/ né pubspec.yaml)
if (-not (Test-Path "windows")) {
    flutter create --platforms=windows --project-name alfred_desktop --org com.alfred .
}
# Icona di Alfred al posto di quella di Flutter
Copy-Item "assets\app_icon.ico" "windows\runner\resources\app_icon.ico" -Force

flutter pub get
flutter build windows --release

if ($Installer) {
    $iscc = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"
    if (-not (Test-Path $iscc)) { $iscc = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe" }
    if (-not (Test-Path $iscc)) { throw "Inno Setup 6 non trovato: installalo da https://jrsoftware.org/isdl.php" }
    & $iscc "installer\alfred.iss"
    Write-Host "Installer pronto in installer\Output"
}
