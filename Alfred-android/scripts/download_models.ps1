# Scarica TUTTI i modelli usati dall'app e li mette in app\src\main\assets (Windows / PowerShell).
# Equivalente dei tre script .sh. Uso, dalla cartella del progetto:
#   powershell -ExecutionPolicy Bypass -File scripts\download_models.ps1
# Al prossimo build Android Studio li impacchetta nell'APK.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # download molto più veloce

$Root   = Split-Path -Parent $PSScriptRoot
$Assets = Join-Path $Root "app\src\main\assets"
$Tmp    = Join-Path ([IO.Path]::GetTempPath()) ("alfred-models-" + [guid]::NewGuid())
New-Item -ItemType Directory -Force -Path $Assets, $Tmp | Out-Null

try {
    # --- Vosk: model-it (comandi), model-en (wake word "Alfred"), model-spk (solo la tua voce) ---
    $vosk = @(
        @{ Name = "vosk-model-small-it-0.22";    Dir = "model-it"  },
        @{ Name = "vosk-model-small-en-us-0.15"; Dir = "model-en"  },
        @{ Name = "vosk-model-spk-0.4";          Dir = "model-spk" }
    )
    foreach ($m in $vosk) {
        Write-Host "-> Scarico $($m.Name)..."
        $zip = Join-Path $Tmp "$($m.Name).zip"
        Invoke-WebRequest -Uri "https://alphacephei.com/vosk/models/$($m.Name).zip" -OutFile $zip
        Expand-Archive -Path $zip -DestinationPath $Tmp -Force
        $dest = Join-Path $Assets $m.Dir
        if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
        Copy-Item -Recurse (Join-Path $Tmp $m.Name) $dest
        # StorageService.sync() di Vosk richiede un file "uuid" in ogni cartella
        [guid]::NewGuid().ToString() | Set-Content -NoNewline -Encoding ascii (Join-Path $dest "uuid")
        Write-Host "   OK $($m.Dir)"
    }

    # --- Coach di allenamento: MediaPipe Pose Landmarker ---
    Write-Host "-> Scarico pose_landmarker_full.task..."
    Invoke-WebRequest -Uri "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/latest/pose_landmarker_full.task" `
        -OutFile (Join-Path $Assets "pose_landmarker_full.task")
    Write-Host "   OK pose_landmarker_full.task"

    # --- Scanner del cibo: AIY food_V1 (Kaggle) ---
    Write-Host "-> Scarico il modello cibo AIY food_V1..."
    $food = Join-Path $Assets "food_v1.tflite"
    try {
        $arc = Join-Path $Tmp "food.tar.gz"
        Invoke-WebRequest -Uri "https://www.kaggle.com/api/v1/models/google/aiy/tfLite/vision-classifier-food-v1/1/download" -OutFile $arc
        $ex = Join-Path $Tmp "food"
        New-Item -ItemType Directory -Force -Path $ex | Out-Null
        tar -xzf $arc -C $ex 2>$null   # tar è incluso in Windows 10/11
        $tfl = Get-ChildItem -Recurse -Path $ex -Filter *.tflite | Select-Object -First 1
        if ($tfl) { Copy-Item $tfl.FullName $food } else { Copy-Item $arc $food }  # a volte arriva già il .tflite
        Write-Host "   OK food_v1.tflite"
    } catch {
        Write-Warning "Download da Kaggle non riuscito ($($_.Exception.Message))."
        Write-Warning "Scaricalo a mano da https://www.kaggle.com/models/google/aiy/tfLite/vision-classifier-food-v1"
        Write-Warning "e copialo in $food  (senza, lo scanner usa il riconoscimento generico di ML Kit)."
    }

    Write-Host "`nFatto. Modelli in $Assets"
    Get-ChildItem $Assets | ForEach-Object {
        $size = if ($_.PSIsContainer) { (Get-ChildItem -Recurse $_.FullName | Measure-Object Length -Sum).Sum } else { $_.Length }
        "{0,-28} {1,8:N1} MB" -f $_.Name, ($size / 1MB)
    }
}
finally {
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}
