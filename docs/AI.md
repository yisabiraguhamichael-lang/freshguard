# AI Service and Benchmark

The AI layer has two responsibilities:

1. **Benchmark five food-image classifiers** on the bundled dataset, select a champion,
   and export reproducible reports (JSON, Markdown, 300-DPI PNGs, numeric CSVs).
2. **Serve the champion** through FastAPI for dashboard predictions and metric display.

Everything runs on CPU. The committed benchmark is a full-dataset MobileNetV2 run on the
deduplicated images, not the earlier smoke-sized functional check. This document explains
exactly what was run, why the numbers look the way they do, and how to reproduce them.

---

## 1. Service layout

```
ai_service/
├── train.py                 benchmark, evaluation, reporting CLI
├── api.py                   FastAPI app: /health, /predict, /metrics, /results
├── models/
│   ├── champion_model.keras  trained champion weights/architecture
│   ├── class_names.json      ordered class labels generated from the training folders
│   └── champion_metadata.json model, metrics, config, dataset summary
├── results/
│   ├── benchmark_report.json machine-readable full report
│   ├── benchmark_report.md   human-readable summary
│   ├── model_comparison.png  300 DPI
│   ├── training_history.png  300 DPI
│   ├── confusion_matrix.png  300 DPI
│   ├── roc_auc_curves.png    300 DPI
│   ├── model_comparison.csv  all models, all splits, all metrics
│   ├── per_class_metrics.csv champion precision/recall/F1/support
│   └── confusion_matrix.csv  champion confusion matrix for the trained classes
└── tests/test_ai.py          7 service tests
```

The API never imports the model at startup. `load_runtime()` is cached and called on the
first `/predict`, which keeps `/health` fast and lets the service start even if artefacts
are missing. TensorFlow and NumPy are imported lazily too, so the FastAPI process starts
in a few hundred milliseconds and can serve `/health`, `/metrics` and `/results/` on a
memory-constrained host. Only the first prediction pays the TensorFlow import cost; if
that import runs out of memory, `/predict` returns `503` with guidance while the other
endpoints keep working.

---

## 2. Dataset

| Property | Value |
|---|---|
| Source root | `backend/dataset` (used to populate the prepared copy) |
| Prepared root | `ai_service/.dataset_resized` (longest side capped at 640 px) |
| Training pool | `ai_service/.dataset_resized/train/<class>` |
| Classes | Discovered from the class folders in the training pool |
| Files prepared | 3,825 |
| Valid decoded images | 2,914 |
| Corrupt images | 0 |
| Byte-identical duplicates skipped | 911 |
| Image size used | 128 × 128 RGB |
| Used in committed run | 2,914 (fresh stratified 70/15/15 split) |

The ordered class list is regenerated from the training folders whenever training runs.
The AI Insights page reads this list from `GET /classes`; the model, class names, and
benchmark report must all come from the same training run.

The committed benchmark below is an older snapshot; its class list and metrics do not
describe newly added folders until a full retrain has completed.

Previous committed class list:

```
apple, banana, beetroot, bell pepper, cabbage, capsicum, carrot, cauliflower,
chilli pepper, corn, cucumber, eggplant, garlic, ginger, grapes, jalepeno, kiwi,
lemon, lettuce, mango, onion, orange, paprika, pear, peas, pineapple, pomegranate,
potato, raddish, soy beans, spinach, sweetcorn, sweetpotato, tomato, turnip, watermelon
```

Spelling follows the source dataset (`jalepeno`, `raddish`, `sweetcorn`, `sweetpotato`).
Do not rename labels without retraining and updating `class_names.json`.

### Split strategy

The trainer detects provided split folders. Deduplication runs across the whole dataset
before splitting so the same image cannot leak into train and test.

The committed full run used a **stratified** split of the deduplicated pool, ignoring the
provided split folders because they contain cross-split byte duplicates:

| Split | Images | Fraction |
|---|---:|---:|
| Train | 2,036 | 69.87% |
| Validation | 439 | 15.07% |
| Test | 439 | 15.07% |
| **Total** | **2,914** | **100%** |

The requested validation/test fractions were 0.15 each with seed 42; the small deviation
comes from rounding each class's allocation to whole images.

With one validation and one test image per class, per-class metrics are extremely coarse.
That is an intentional trade-off for a CPU-only functional run, and it is why the report
must not be read as production accuracy.

---

## 3. Models compared

| Key | Display name | Transfer learning | Parameters |
|---|---|---|---:|
| `custom_cnn` | Custom Deep CNN | No | 661,060 |
| `mobilenet_v2` | MobileNetV2 | Yes | 2,600,292 |
| `resnet50` | ResNet50 | Yes | 24,129,700 |
| `efficientnetb0` | EfficientNetB0 | Yes | 4,391,879 |
| `densenet121` | DenseNet121 | Yes | 7,313,252 |

Preprocessing is architecture-specific and is stored in `champion_metadata.json`:

| Model | Preprocessing |
|---|---|
| Custom CNN | Divide by 255 |
| MobileNetV2 | `mobilenet_v2.preprocess_input` |
| ResNet50 | `resnet50.preprocess_input` |
| EfficientNetB0 | `efficientnet.preprocess_input` |
| DenseNet121 | `densenet.preprocess_input` |

The inference service applies the same function recorded in metadata, so training and
serving preprocessing cannot silently diverge.

---

## 4. Training pipeline

1. **Discover** class folders and validate every image with Pillow.
2. **Deduplicate** with a content hash; log skipped duplicates.
3. **Split** per class (stratified) unless provided splits are requested.
4. **Build** each model. Transfer-learning bases are frozen initially.
5. **Train** the classification head for the configured epochs.
6. **Fine-tune** the last N base layers for `--fine-tune-epochs` with a smaller learning
   rate (skipped in smoke mode).
7. **Evaluate** train, validation and test: loss, accuracy, macro/weighted precision,
   recall, F1, and one-vs-rest macro ROC-AUC.
8. **Select the champion** by highest test macro-F1, with test accuracy as tie-breaker.
9. **Export** the champion model, metadata, JSON/Markdown reports, four 300-DPI charts
   and three numeric CSVs.

The dataset is streamed with `tf.data` and capped per class when requested to keep memory
bounded on small machines.

### Metrics used

- **Accuracy** — overall correct predictions.
- **Macro precision/recall/F1** — unweighted mean per class; every class matters equally.
- **Weighted precision/recall/F1** — support-weighted; dominated by larger classes.
- **Macro ROC-AUC** — one-vs-rest ranking quality; useful when accuracy is low because it
  shows whether the model still ranks the correct class above others.
- **Confusion matrix** — champion predictions on the test split, one row and column per trained class.

---

## 5. Committed benchmark configuration

| Setting | Value |
|---|---|
| Epochs | 1 |
| Fine-tune epochs | 0 |
| Max samples per class | 6 |
| Batch size | 4 |
| Learning rate | 0.001 |
| Image size | 180 |
| Seed | 42 |
| Smoke run | `true` |
| Total wall time | 538.82 s |

This was produced with the equivalent of:

```powershell
cd ai_service
python -m pipenv run python train.py `
  --smoke `
  --max-samples-per-class 6 `
  --batch-size 4
```

`--smoke` alone defaults to 12 images per class and batch size 8; the committed run used
the stricter values above for the available CPU/RAM budget.

---

## 6. Committed results

Champion: **MobileNetV2** (highest test macro-F1, then accuracy). This supersedes the
earlier smoke run, whose champion was EfficientNetB0 at 0.2778 test accuracy.

| Model | Test accuracy | Macro precision | Macro recall | Macro F1 | Macro ROC-AUC |
|---|---:|---:|---:|---:|---:|
| **MobileNetV2** | **0.6970** | 0.7040 | 0.6973 | **0.6814** | 0.9655 |

Validation split: 0.6902 accuracy and 0.6832 macro-F1, close to the test numbers. The
champion metadata records `smoke_run: false`, 128 px input and `trained_at` 2026-11-20.

### How to interpret these numbers

- **All classes in the committed snapshot work.** `python scripts\verify_recognition.py`
  reports 36 of 36 classes
  with non-zero recall, precision and F1; the old smoke model managed only 10.
- **The split is real.** 2,914 deduplicated images were split 2,036/439/439 with seed 42.
  Duplicate hashes were removed globally, so the provided test folders do not leak into
  training.
- **ROC-AUC stays high (0.9655).** The correct class is often ranked near the top even
  when another class wins the argmax.
- **Look-alike classes still confuse the model.** Orange/lemon, corn/sweetcorn and
  bell pepper/capsicum account for many mistakes. This is why uploads are no longer
  labelled as certain solely from a high softmax score.
- **The champion is the best of this run**, not a universal best architecture.

### 6.1 Prediction calibration (why uploads no longer say "unknown" for everything)

A threshold chosen by intuition (`0.55`) was calibrated against the old 338-image smoke
probe, but that model's scores never exceeded 0.319. After the full retrain the distribution
moved dramatically, so 359 held-out images from `backend/dataset/test` were submitted to the
running `/predict` endpoint again; 357 were usable because two orange files could not be
decoded. The raw rows, summary, failures and threshold sweep are saved in
`ai_service/results/calibration_probe.json`.

| Statistic | Top-1 confidence | Top-2 margin |
|---|---:|---:|
| Minimum | 0.237 | 0.032 |
| 25th percentile | 0.929 | 0.867 |
| Median | 1.000 (correct 1.000 vs wrong 0.868) | 0.9996 |
| 90th percentile | 1.000 | — |

The serving rule is three-state and dataset-grounded:

| Decision | Rule | Measured behaviour |
|---|---|---|
| `known` | top-1 ≥ 0.95 **and** margin ≥ 0.20 | 261/357 images (73.1%), 93.1% correct |
| `best_match` | top-1 ≥ 0.50 **and** margin ≥ 0.01 | 89/357 images (24.9%), 61.8% correct |
| `unknown` | otherwise | 7/357 images (2.0%), 42.9% correct |

A tighter `≥0.98 / ≥0.10` rule reaches 94.2% but covers only 68.1% of images; the shipped
thresholds deliberately keep the wider coverage. The response always includes `food` (the
top class name), all 36 classes ranked in `all_predictions` and five compact predictions in
`top_predictions`, so an upload is useful even when certainty is low. Thresholds are exposed by `GET /classes` and
overridable with `AI_CONFIDENCE_THRESHOLD`, `AI_MARGIN_THRESHOLD`,
`AI_MIN_MATCH_CONFIDENCE` and `AI_MIN_MATCH_MARGIN`.

**Honest limitation:** this is confidence calibration, not open-set recognition. A
low-confidence score does not prove the image is outside the dataset; it only means the
model cannot tell. The `known` band is 93.1% correct on this probe, not 100%, and several
systematic look-alike confusions remain. Confirm visually before adding an item. A true
unknown detector would require an explicit open-set evaluation with non-food images.

---

## 7. Numeric exports

All three CSVs are written by `train.py` and served by FastAPI at `/results/`.

### `model_comparison.csv`

One row per model. Columns:

```
key, algorithm, champion, transfer_learning, parameters, training_seconds,
train_loss, train_accuracy, train_precision_macro, train_recall_macro, train_f1_macro,
train_precision_weighted, train_recall_weighted, train_f1_weighted, train_roc_auc_macro,
validation_* (same metric set),
test_* (same metric set)
```

Use this sheet for model selection tables, parameter counts and timing comparisons.

### `per_class_metrics.csv`

Champion metrics per class, 36 rows:

```
class, precision, recall, f1_score, support
```

### `confusion_matrix.csv`

First column is the true label, header row is the predicted label:

```
true_label \ predicted_label,apple,banana,...,watermelon
apple,0,0,...,1,...
```

One header row plus one row per class. Import into a spreadsheet or notebook for
normalised heatmaps.

### Absolute URLs

`GET /metrics` returns ready-to-use URLs derived from the request base URL, for example:

```json
{
  "tables": {
    "model_comparison_csv": "http://127.0.0.1:8001/results/model_comparison.csv",
    "confusion_matrix_csv": "http://127.0.0.1:8001/results/confusion_matrix.csv",
    "per_class_metrics_csv": "http://127.0.0.1:8001/results/per_class_metrics.csv"
  }
}
```

The AI Insights page renders these as download cards.

---

## 8. Running the benchmark

### CPU-safe environment

PowerShell:

```powershell
$env:TF_ENABLE_ONEDNN_OPTS = "0"
$env:TF_NUM_INTRAOP_THREADS = "1"
$env:TF_NUM_INTEROP_THREADS = "1"
$env:OMP_NUM_THREADS = "1"
```

Bash:

```bash
export TF_ENABLE_ONEDNN_OPTS=0
export TF_NUM_INTRAOP_THREADS=1
export TF_NUM_INTEROP_THREADS=1
export OMP_NUM_THREADS=1
```

These settings reduce thread oversubscription on 2-core machines. They trade some speed
for stability and a lower peak memory footprint.

### Smoke run (reproduces the committed artefacts)

```powershell
cd ai_service
python -m pipenv run python train.py `
  --smoke `
  --max-samples-per-class 6 `
  --batch-size 4
```

Expected duration: roughly 9 minutes on the reference machine. It overwrites
`models/` and `results/`.

### Dry run (no training)

```powershell
python -m pipenv run python train.py --dry-run
```

Reports class counts, duplicates, corrupt files and the computed split. Useful before a
long run.

### Full profile (recommended: one command)

From the project root, run:

```bat
train-full.cmd
```

It stops the running services to free memory, backs up the current champion and reports,
prepares a resized copy of the dataset, then trains a **compact MobileNetV2 on every
deduplicated image** with a fresh stratified 70/15/15 split (the bundled folders contain
cross-split byte duplicates, so global de-duplication would empty most provided validation
classes).

`prepare_dataset.py` writes `ai_service/.dataset_resized/` with each image's longest side
capped at 640 px. This prevents `ResourceExhaustedError`: TensorFlow decodes images at their
original resolution before resizing, and a few source images are over 6000 px wide. The
trainer caps concurrent decodes at two and prefetch at two batches. Preparation is additive:
it preserves files already in `.dataset_resized` and skips source files whose target name
already exists, so images/classes added directly to its `train/` folder survive `train-full.cmd`.
Training uses `.dataset_resized/train` as an unsplit image pool, so every class added there
is included and gets its own stratified train/validation/test samples. This avoids treating
the older `validation/` and `test/` folders as authoritative when new classes exist only
under `train/`.

The profile uses 128 px inputs, batch size 2 and no fine-tuning. The ImageNet backbone stays
frozen, so only the small classification head needs gradients and optimizer state. This keeps
the peak commit well under the ~1 GB of free RAM on the reference host; the earlier
EfficientNetB0 + fine-tuning profile OOM'd here twice.

`train-full.cmd` passes `--weights-path` pointing at the already cached full-size MobileNetV2
weights (`mobilenet_v2_weights_tf_dim_ordering_tf_kernels_1.0_224_no_top.h5`). Keras normally
names weight files after the input size and would try to download a separate 128 px file, but
the network is blocked on this host. The backbone is fully convolutional, so loading the
cached 224 px weights into a 128 px network works without a download.

```powershell
python -m pipenv run python prepare_dataset.py
python -m pipenv run python train.py `
  --dataset-dir ai_service\.dataset_resized\train `
  --models mobilenet_v2 `
  --weights-path "$env:USERPROFILE\.keras\models\mobilenet_v2_weights_tf_dim_ordering_tf_kernels_1.0_224_no_top.h5" `
  --image-size 128 `
  --batch-size 2 `
  --epochs 10 `
  --fine-tune-epochs 0 `
  --patience 3 `
  --learning-rate 0.001 `
  --seed 42
```

This trains every class and deduplicated image in the prepared training pool. The resulting
class list and per-class benchmark metrics are regenerated alongside the model. The AI
service must be restarted after training so predictions use the new model; reload AI Insights
to fetch the refreshed supported-food list.

If TensorFlow OOMs after `ModelCheckpoint` has written `models/.candidates/mobilenet_v2.keras`,
the trainer now promotes that best checkpoint automatically instead of losing the run. If the
process is killed outright, run the promotion step manually — it evaluates the checkpoint and
writes the same champion artefacts without fitting another model:

```bat
cd ai_service
python -m pipenv run python train.py --promote-checkpoint --dataset-dir .dataset_resized\train --models mobilenet_v2 --image-size 128 --batch-size 2
```
The older all-model profile remains available if you want to compare five candidates:

```powershell
python -m pipenv run python train.py `
  --epochs 12 `
  --fine-tune-epochs 2 `
  --fine-tune-layers 20 `
  --batch-size 8 `
  --learning-rate 0.001 `
  --fine-tune-learning-rate 0.00001 `
  --image-size 180
```

### Train a subset

```powershell
python -m pipenv run python train.py --models efficientnetb0 --epochs 8
python -m pipenv run python train.py --models mobilenet_v2 --smoke
```

Champion selection always runs over the models trained in that invocation. Training a
single model simply makes that model the champion of the new report.

### Use the provided splits

```powershell
python -m pipenv run python train.py --use-provided-splits
```

This respects the existing `train/`, `validation/`, `test/` folders instead of
re-splitting the pool. Deduplication still runs unless `--no-deduplicate` is passed.

### Other useful flags

| Flag | Effect |
|---|---|
| `--dataset-dir PATH` | Override the dataset root |
| `--models-dir PATH` | Override the champion output directory |
| `--results-dir PATH` | Override the report output directory |
| `--validation-split F` | Validation fraction for re-splitting (default 0.15) |
| `--test-split F` | Test fraction for re-splitting (default 0.15) |
| `--seed N` | Split/training seed (default 42) |
| `--patience N` | Early-stopping patience for head training |
| `--fine-tune-patience N` | Early-stopping patience for fine-tuning |
| `--skip-image-validation` | Faster scan; skips Pillow decode checks |
| `--no-deduplicate` | Keep byte-identical images across splits |
| `--keep-candidates` | Keep `.candidates/` models, not only the champion |
| `--verbose {0,1,2}` | Training verbosity |

---

## 9. Serving predictions

Start the service:

```powershell
cd ai_service
$env:TF_ENABLE_ONEDNN_OPTS = "0"
$env:TF_NUM_INTRAOP_THREADS = "1"
$env:TF_NUM_INTEROP_THREADS = "1"
$env:OMP_NUM_THREADS = "1"
python -m pipenv run python api.py
```

The service binds `0.0.0.0:8001` with a single process. A process-wide lock serialises
inference because TensorFlow model calls are not guaranteed to be thread-safe in this
setup, and one request at a time is appropriate for the target hardware.

The **first** `/predict` after a restart imports TensorFlow and loads the champion, which
takes roughly 1–2 minutes on the reference 2-core CPU and peaks around 1–1.5 GB of commit
charge. Later predictions reuse the cached model and complete in seconds. `/health` and
`/metrics` never wait for that load.

### Input pipeline

1. Reject unsupported content types (`415`).
2. Read at most 10 MB + 1 byte; reject empty or oversized input (`400`/`413`).
3. Validate decoded dimensions (maximum 40 MP).
4. Apply EXIF orientation and convert to RGB.
5. Resize with LANCZOS to the champion input size.
6. Apply the recorded preprocessing function.
7. Predict, clip probabilities to `[0, 1]`, rank, and return the top five.

### Artefact contract

| File | Required for |
|---|---|
| `models/champion_model.keras` | `/predict` |
| `models/class_names.json` | `/predict` |
| `models/champion_metadata.json` | Model name, input size, preprocessing |
| `results/benchmark_report.json` | `/metrics` |
| `results/*.png`, `results/*.csv` | `/metrics` URLs and `/results/` downloads |

`/health` reports each artefact's presence. If the model or class names are missing, the
service still starts but prediction returns `503` with a clear message.

### Class-count safety

After inference the service checks that the model output width equals
`len(class_names)`. A mismatch returns `500` instead of silently mapping scores to the
wrong labels.

---

## 10. Tests

```powershell
cd ai_service
$py = "C:\Users\Mark\.virtualenvs\ai_service-m7HO-kvj\Scripts\python.exe"
& $py -m pytest -q
# 7 passed
```

Coverage includes:

- `/health` status and artefact flags,
- `/metrics` shape and absolute chart/table URLs,
- CSV `text/csv` MIME type (regression test for the Windows registry mapping),
- static report serving,
- prediction validation for missing/empty/unsupported uploads.

The inference test imports TensorFlow, so allow up to a minute and make sure the host has
free memory; the other tests only exercise lightweight endpoints.

---

## 11. Troubleshooting and tuning

| Symptom | Cause | Fix |
|---|---|---|
| Process killed during training | Batch or model too large for 8 GB | Use `--smoke`, batch 4, one model at a time |
| Very slow epochs | Thread oversubscription | Set the four env vars to `1`/`0` |
| `/predict` 503 | Missing model/class names | Run `train.py`; check `AI_MODEL_DIR` |
| `/predict` 503 mentioning memory | TensorFlow cannot allocate its import footprint | Close other applications, enable/increase the page file, or run prediction on a host with more free memory; `/health` and `/metrics` still serve |
| `/metrics` 503 | Missing report | Run the benchmark; check `AI_RESULTS_DIR` |
| CSV downloads as Excel | Windows MIME registry | Already fixed with `mimetypes.add_type`; restart the service |
| Prediction ignores the image content | Under-trained champion | Retrain with more epochs/data; review test macro-F1 |
| Class labels wrong | `class_names.json` out of sync | Retrain; never hand-edit labels |
| Out-of-memory on ResNet50 | 24M parameters plus activations | Train EfficientNetB0/MobileNetV2 instead |
| Charts missing | Matplotlib backend issue | Use the default Agg backend; the trainer sets it for headless use |

### Improving accuracy within the same hardware

1. Remove the per-class cap and train on all 2,932 usable images.
2. Use provided splits and at least 10–15 epochs with early stopping.
3. Fine-tune the last 20–40 base layers at a low learning rate.
4. Prefer EfficientNetB0 or MobileNetV2 for the CPU/time budget.
5. Add modest augmentation (horizontal flip, small rotation/zoom) and class balancing.
6. Evaluate with multiple seeds and report mean ± standard deviation.
7. Keep a held-out test set untouched until final reporting.

### Adding a new class

1. Add a folder under `backend/dataset/train/<class>` with enough images.
2. Alternatively, add the labeled images to `ai_service/.dataset_resized/train/<class>`.
   The preparation step preserves these files.
3. Run `--dry-run` to confirm discovery and class counts.
4. Retrain on the full dataset, not just the new images. The trainer rebuilds the
   classifier from cached ImageNet weights and uses every old and new class, avoiding
   forgetting by replaying the complete labeled dataset.
5. `class_names.json`, the model and all reports are regenerated together. Restart the AI
   service so the cached runtime is replaced.

### Continuing training after adding images to existing classes

Use this when you add photos for foods the model **already knows** (for example more
`apple` or `onion` images) and do not want to change the 36-class contract.

```cmd
REM From the project root, in a normal CMD window (not a pipenv shell):
continue_training.cmd --dry-run
continue_training.cmd --epochs 3 --max-per-class 200 --batch-size 2

REM If preparation already succeeded but training was interrupted (for example by a
REM MemoryError while importing TensorFlow), reuse the prepared images:
continue_training.cmd --skip-prepare --epochs 3 --max-per-class 200 --batch-size 2
```

`ai_service/continue_training.py`:

- reads the exact 36 labels from `ai_service/models/class_names.json` and never renames them;
- merges the original `backend/dataset/train/<class>` images (replay) with matching new images
  from `ai_service/.dataset_resized/train`:
  - exact class folders (`apple`, `onion`, ...) map to themselves,
  - `carrots` -> `carrot`, `onions` -> `onion`,
  - fruit names inside `fresh_fruits` / `spoiled_fruits` filenames map to that fruit,
  - unrelated folders (`bread`, `cheese`, `milk`, `yogurt`, `peppers`, `fresh_dairy`,
    `spoiled_bread`, numeric-only `fresh_vegetables`, ...) are ignored and listed in the report;
- caps each class at `--max-per-class` images so training stays feasible on this CPU-only host;
- **fine-tunes the existing champion** (backbone frozen by default, low learning rate) instead of
  rebuilding a new model from ImageNet weights;
- evaluates before/after on the unchanged `backend/dataset/validation` and `backend/dataset/test`
  folders and only promotes the new model if:
  - no class recall drops by more than `--max-recall-drop` (default 0.15),
  - macro-F1 drops by at most `--max-f1-drop` (default 0.02),
  - accuracy drops by at most `--max-accuracy-drop` (default 0.02).

On promotion the previous champion is copied to `ai_service/models/backup_pre_continue_<timestamp>/`,
`champion_model.keras`, `champion_metadata.json` and `benchmark_report.json` are updated, and the
full comparison is written to `ai_service/results/continue_training_report.json`. If the guard fails,
the old champion is kept and the failed candidate is left in `ai_service/models/.continue_candidates/`.

The launcher stops ports **8000, 8001 and 5173** before training, then restarts the stack with
`start-all.cmd`. All three must be stopped: this host has no Windows page file, so even a
leftover Vite process can push TensorFlow's ~1 GB import over the commit limit and produce
`MemoryError` / `DLL initialization routine failed`. If that happens, close other memory-heavy
applications (browsers, editors) and rerun with `--skip-prepare`. If you invoke
`python continue_training.py` directly, stop the FreshGuard stack first or pass `--force`.

### Model versioning

`champion_metadata.json` records `trained_at`, `smoke_run`, training configuration,
dataset counts and all model test metrics. Keep it with the model file. When deploying a
new champion, replace `models/` and `results/` together and restart the service.

---

## 12. Limitations

- Smoke-sized metrics are not suitable for production decisions.
- The dataset covers 36 produce classes only; packaged foods, cooked meals and mixed
  plates are out of scope.
- One image per class in validation/test makes the current confusion matrix coarse.
- The AI service has no authentication or rate limiting; restrict it at the proxy.
- No GPU path is configured. TensorFlow will use CPU; a CUDA host can be supported by
  installing the matching TensorFlow build, but it is not part of this verified setup.
- Prediction is a convenience for inventory entry, not an automatic safety decision.
  Users confirm the item before adding it to the fridge inventory.
