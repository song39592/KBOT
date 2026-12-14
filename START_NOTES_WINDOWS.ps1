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
    if ($LASTEXITCODE -ne 0) { throw "Notes V9 model dependency installation failed." }
}
$cozeEnv = Join-Path $PSScriptRoot ".env.coze"
if (Test-Path -LiteralPath $cozeEnv) {
    & $python "$core/run_notes_windows.py" --ai-env $cozeEnv
} else {
    & $python "$core/run_notes_windows.py"
}
