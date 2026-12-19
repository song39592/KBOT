param(
    [switch]$PdfCoze,
    [switch]$PrepareV10,
    [string]$Tessdata
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$core = Join-Path $PSScriptRoot "HKU_CoLearning_KBot_Formal_v8.0.13"
$python = Join-Path $PSScriptRoot ".notes-venv/Scripts/python.exe"
if (!(Test-Path $python)) {
    py -3.11 -m venv .notes-venv
    if ($LASTEXITCODE -ne 0) { throw "Install Python 3.11 and retry." }
    & $python -m pip install -r "$core/requirements.txt"
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
}
& $python -c "import importlib.util as u, sys; sys.exit(not all(u.find_spec(m) for m in ('sentence_transformers', 'torch', 'transformers', 'numpy')))"
if ($LASTEXITCODE -ne 0) {
    & $python -m pip install -r "$core/requirements-notes-lab.txt"
    if ($LASTEXITCODE -ne 0) { throw "Notes model dependency installation failed." }
}
if ($PrepareV10) {
    & $python "$core/scripts/prepare_notes_v10.py" --download
    if ($LASTEXITCODE -ne 0) { throw "The Notes V10 model could not be prepared." }
} else {
    & $python "$core/scripts/prepare_notes_v10.py"
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "MiniLM verification failed. Check the model files and run git lfs pull. Model-dependent requests may use V9."
    }
}
if ($Tessdata) {
    if (!(Test-Path -LiteralPath (Join-Path $Tessdata "eng.traineddata"))) {
        throw "Pass a Tesseract directory containing eng.traineddata."
    }
    $env:KBOT_TESSDATA = (Resolve-Path -LiteralPath $Tessdata).Path
}
if ($env:KBOT_TESSDATA) {
    & $python -c "import tesserocr, rapidocr_onnxruntime"
    if ($LASTEXITCODE -ne 0) {
        & $python -m pip install -r "$core/requirements-pdf-ocr.txt"
        if ($LASTEXITCODE -ne 0) { throw "PDF OCR dependency installation failed." }
    }
} else {
    Write-Warning "Set KBOT_TESSDATA or pass -Tessdata for local image OCR. PDF text and formula extraction are still available."
}
$modeArg = if ($PdfCoze) { "--pdf-coze" } else { "--pdf-local" }
$cozeEnv = Join-Path $PSScriptRoot ".env.coze"
if (Test-Path -LiteralPath $cozeEnv) {
    & $python "$core/run_notes_windows.py" --ai-env $cozeEnv $modeArg
} else {
    & $python "$core/run_notes_windows.py" $modeArg
}
