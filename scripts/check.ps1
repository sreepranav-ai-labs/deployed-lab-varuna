# One command to test, run and score the lab (Windows PowerShell).
#   .\scripts\check.ps1                                    # m1: tests + rule baseline on golden + baseline gate
#   .\scripts\check.ps1 -Milestone m2                      # m2: tests + scripted investigator on golden + m2 baseline gate
#   .\scripts\check.ps1 -Milestone m2 -Split dev -Gate m2_local -Limit 5          # with a local model (set LAB_PROVIDER/LAB_MODEL first)
#   .\scripts\check.ps1 -Milestone m2 -Split dev -Gate m2_local -Repeats 3 -Temperature 0.7
#   .\scripts\check.ps1 -Milestone m2 -Split dev -Gate m2_local -Mode workflow -Temperature 0.7
param(
    [string]$Milestone = "m1",
    [string]$Split = "golden",
    [string]$Gate = "",
    [int]$Limit = 0,
    [string]$Mode = "agent",
    [int]$Repeats = 1,
    [double]$Temperature = 0.0,
    [string]$Compare = ""
)
$ErrorActionPreference = "Stop"
Write-Host "== 1/3 Unit tests" -ForegroundColor Cyan
pytest -q
if ($LASTEXITCODE -ne 0) { Write-Host "Tests failed. Stop here and share the output." -ForegroundColor Red; exit 1 }
if ($Milestone -eq "m1") {
    if ($Gate -eq "") { $Gate = "baseline" }
    $out = "runs/$Gate-$Split"
    Write-Host "== 2/3 Run m1 ($Split, provider: $($env:LAB_PROVIDER))" -ForegroundColor Cyan
    python -m varuna_lab.phase1.run --split $Split --out $out --limit $Limit
    if ($LASTEXITCODE -ne 0) { exit 1 }
    Write-Host "== 3/3 Score against the '$Gate' gate" -ForegroundColor Cyan
    python evals/run_eval.py --run $out --split $Split --gate $Gate
    exit $LASTEXITCODE
}
if ($Gate -eq "") { $Gate = "m2_baseline" }
$out = "runs/m2-$Mode-$Split"
Write-Host "== 2/3 Run m2 $Mode ($Split, $Repeats run(s), temperature $Temperature, provider: $($env:LAB_PROVIDER))" -ForegroundColor Cyan
python -m varuna_lab.phase2.run --split $Split --mode $Mode --repeats $Repeats --temperature $Temperature --out $out --limit $Limit
if ($LASTEXITCODE -ne 0) { exit 1 }
Write-Host "== 3/3 Score against the '$Gate' gate" -ForegroundColor Cyan
if ($Compare -ne "") {
    python evals/run_eval_m2.py --run $out --split $Split --gate $Gate --compare $Compare
} else {
    python evals/run_eval_m2.py --run $out --split $Split --gate $Gate
}
exit $LASTEXITCODE
