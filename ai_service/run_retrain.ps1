$ErrorActionPreference = 'Continue'
Set-Location $PSScriptRoot

$py = Join-Path $env:USERPROFILE '.virtualenvs\ai_service-m7HO-kvj\Scripts\python.exe'
if (-not (Test-Path $py)) {
    $py = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
}
$weights = Join-Path $env:USERPROFILE '.keras\models\mobilenet_v2_weights_tf_dim_ordering_tf_kernels_1.0_224_no_top.h5'

$log = Join-Path $PSScriptRoot 'results\retrain_balanced.log'
$done = Join-Path $PSScriptRoot 'results\retrain_done.txt'
Remove-Item $done -ErrorAction SilentlyContinue

& $py train.py `
    --models mobilenet_v2 `
    --dataset-dir .dataset_resized\train `
    --image-size 128 `
    --epochs 12 `
    --fine-tune-epochs 3 `
    --fine-tune-layers 20 `
    --batch-size 2 `
    --class-weights balanced `
    --weights-path $weights `
    --verbose 2 *>&1 | Out-File -FilePath $log -Encoding utf8

"EXIT=$LASTEXITCODE" | Out-File -FilePath $done -Encoding utf8
