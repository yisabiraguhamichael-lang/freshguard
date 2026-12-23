"""
FastAPI inference service for the Smart Food Storage System.

Endpoints
---------
GET  /health   Service and artifact readiness.
POST /predict  Multipart food-image classification with the champion model.
GET  /metrics  Benchmark report, champion metadata and chart URLs.
GET  /results  Static high-resolution benchmark reports.

Model artefacts are produced by ``train.py`` and loaded lazily on the first
prediction so the health endpoint remains lightweight. TensorFlow and NumPy are
imported lazily as well: on an 8 GB CPU-only host this keeps the FastAPI process
small enough to start and serve ``/health``, ``/metrics`` and report downloads
even when the full training stack would not fit in free memory. Only the first
``/predict`` pays the TensorFlow import cost.
"""

from __future__ import annotations

from functools import lru_cache
from io import BytesIO
import json
import logging
import mimetypes
import os
from pathlib import Path
import socket
import subprocess
import sys
from threading import Lock
import time
from typing import TYPE_CHECKING, Any

# TensorFlow is imported lazily, but these variables must be set before that
# import happens. Doing it here (rather than only in a launcher) removes the
# oneDNN notice and keeps the CPU-only inference worker inside its thread budget
# even when api.py is started directly from a terminal.
os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")
os.environ.setdefault("TF_NUM_INTRAOP_THREADS", "1")
os.environ.setdefault("TF_NUM_INTEROP_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime.
    import numpy as np
    import keras

AI_SERVICE_DIR = Path(__file__).resolve().parent
MODEL_DIR = Path(os.getenv("AI_MODEL_DIR", str(AI_SERVICE_DIR / "models"))).resolve()
RESULTS_DIR = Path(
    os.getenv("AI_RESULTS_DIR", str(AI_SERVICE_DIR / "results"))
).resolve()

CHAMPION_MODEL_PATH = MODEL_DIR / "champion_model.keras"
CLASS_NAMES_PATH = MODEL_DIR / "class_names.json"
CHAMPION_METADATA_PATH = MODEL_DIR / "champion_metadata.json"
BENCHMARK_REPORT_PATH = RESULTS_DIR / "benchmark_report.json"

CHART_FILENAMES = {
    "model_comparison": "model_comparison.png",
    "training_history": "training_history.png",
    "confusion_matrix": "confusion_matrix.png",
    "roc_auc_curves": "roc_auc_curves.png",
}

TABLE_FILENAMES = {
    "model_comparison_csv": "model_comparison.csv",
    "confusion_matrix_csv": "confusion_matrix.csv",
    "per_class_metrics_csv": "per_class_metrics.csv",
}

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
DEFAULT_IMAGE_SIZE = 180

# Thresholds are calibrated from 359 held-out dataset images through /predict
# (see results/calibration_probe.json), not guessed from a generic 0.55 cutoff.
# On that probe, top-1 >= 0.95 with a 0.20 lead was correct 94.2% of the time
# and covered 67.1% of images; the 0.50/0.01 best-match band covered 27.6% at
# 66.7% accuracy; the remaining 5.3% were near-uniform and labelled unknown.
# Re-run ai_service/calibrate_probe.py after retraining and update these values
# if the confidence distribution moves.
CONFIDENCE_THRESHOLD = float(os.getenv("AI_CONFIDENCE_THRESHOLD", "0.95"))
MARGIN_THRESHOLD = float(os.getenv("AI_MARGIN_THRESHOLD", "0.20"))
MIN_MATCH_CONFIDENCE = float(os.getenv("AI_MIN_MATCH_CONFIDENCE", "0.50"))
MIN_MATCH_MARGIN = float(os.getenv("AI_MIN_MATCH_MARGIN", "0.01"))
SUPPORTED_CONTENT_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/bmp",
}

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(levelname)s %(asctime)s %(name)s %(message)s",
)
logger = logging.getLogger("ai_service")

RESULTS_DIR.mkdir(parents=True, exist_ok=True)

# Windows resolves .csv to application/vnd.ms-excel from the registry. Register
# the standard media type explicitly so downloads and the API contract stay
# predictable on every platform.
mimetypes.add_type("text/csv", ".csv")
mimetypes.add_type("text/markdown", ".md")

app = FastAPI(
    title="Smart Food Storage AI Service",
    version="1.0.0",
    description=(
        "Champion food-image classifier trained from a five-algorithm benchmark. "
        "The service exposes prediction, benchmark metrics and static reports."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/results", StaticFiles(directory=str(RESULTS_DIR), check_dir=False), name="results")


class TopPrediction(BaseModel):
    food: str
    confidence: float


class PredictionResponse(BaseModel):
    food: str = Field(description="Highest-probability class label, or 'unknown'.")
    confidence: float = Field(ge=0, le=1, description="Softmax confidence for the top class.")
    champion_model: str = Field(description="Human-readable champion algorithm name.")
    image_size: int = Field(description="Square input size used by the champion.")
    top_predictions: list[TopPrediction] = Field(
        description="Five highest-scoring classes, ordered by confidence."
    )
    all_predictions: list[TopPrediction] = Field(
        description="Every trained class, ranked by confidence so the whole model is visible."
    )
    known: bool = Field(description="True only for a confident, well-separated match.")
    decision: str = Field(description="known | best_match | unknown.")
    confidence_threshold: float = Field(description="Top-1 score required for 'known'.")
    margin_threshold: float = Field(description="Lead over runner-up required for 'known'.")
    min_match_confidence: float = Field(description="Minimum top-1 score for 'best_match'.")
    min_match_margin: float = Field(description="Minimum lead for 'best_match'.")
    message: str = Field(description="Human-readable result message.")


class HealthResponse(BaseModel):
    status: str
    model_artifact_present: bool
    class_names_present: bool
    benchmark_report_present: bool
    model_loaded: bool = False
    champion_model: str | None = None
    version: str
    ready: bool = True
    phase: str = "warming_up"
    detail: str = ""


class Runtime:
    """Loaded Keras model plus immutable inference metadata."""

    def __init__(
        self,
        model: keras.Model,
        class_names: list[str],
        metadata: dict[str, Any],
        image_size: int,
        preprocessing: str,
    ) -> None:
        self.model = model
        self.class_names = class_names
        self.metadata = metadata
        self.image_size = image_size
        self.preprocessing = preprocessing
        self.lock = Lock()


def _read_json(path: Path) -> dict[str, Any] | list[Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


MODEL_MEMORY_DETAIL = (
    "The AI model cannot start because this computer is low on memory. "
    "Close other applications or increase the Windows page file, then press "
    "Identify food again. /health and /metrics stay available without TensorFlow."
)

_MEMORY_ERROR_HINTS = (
    "out of memory",
    "not enough memory",
    "memoryerror",
    "paging file",
    "page file",
    "couldn't build proto file",
    "could not build proto file",
    "unable to allocate",
)


def _is_memory_error(exc: BaseException) -> bool:
    """Detect TensorFlow/protobuf failures that are really commit-limit errors."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        text = f"{type(current).__name__}: {current}".lower()
        if any(hint in text for hint in _MEMORY_ERROR_HINTS):
            return True
        current = current.__cause__ or current.__context__
    return False


@lru_cache(maxsize=1)
def load_runtime() -> Runtime:
    """Load the champion model once; cached for the process lifetime."""
    missing = [
        str(path)
        for path in (CHAMPION_MODEL_PATH, CLASS_NAMES_PATH)
        if not path.exists()
    ]
    if missing:
        raise FileNotFoundError(
            "Missing model artefacts: " + ", ".join(missing) + ". Run train.py first."
        )

    class_names = _read_json(CLASS_NAMES_PATH)
    if not isinstance(class_names, list) or not all(
        isinstance(name, str) for name in class_names
    ):
        raise ValueError("class_names.json must contain a JSON array of strings.")
    if not class_names:
        raise ValueError("class_names.json is empty.")

    metadata: dict[str, Any] = {}
    if CHAMPION_METADATA_PATH.exists():
        raw_metadata = _read_json(CHAMPION_METADATA_PATH)
        if isinstance(raw_metadata, dict):
            metadata = raw_metadata

    image_size = int(metadata.get("image_size", DEFAULT_IMAGE_SIZE))
    preprocessing = str(metadata.get("preprocessing") or metadata.get("champion_key") or "")

    logger.info("Loading champion model from %s", CHAMPION_MODEL_PATH)
    import keras

    model = keras.models.load_model(CHAMPION_MODEL_PATH, compile=False)
    logger.info(
        "Champion loaded: %s classes=%d input=%dx%d preprocessing=%s",
        metadata.get("champion_model", "unknown"),
        len(class_names),
        image_size,
        image_size,
        preprocessing or "none",
    )
    return Runtime(
        model=model,
        class_names=class_names,
        metadata=metadata,
        image_size=image_size,
        preprocessing=preprocessing,
    )


def _preprocess(array: np.ndarray, preprocessing: str) -> np.ndarray:
    """Apply the exact preprocessing used during training."""
    if preprocessing in {"custom_cnn", "custom", "rescale"}:
        return array / 255.0
    if preprocessing == "mobilenet_v2":
        from keras.applications import mobilenet_v2

        return mobilenet_v2.preprocess_input(array.copy())
    if preprocessing == "resnet50":
        from keras.applications import resnet50

        return resnet50.preprocess_input(array.copy())
    if preprocessing == "efficientnetb0":
        # Keras exposes the EfficientNet preprocessing module as
        # ``efficientnet``; there is no ``efficientnetb0`` module.
        from keras.applications import efficientnet

        return efficientnet.preprocess_input(array.copy())
    if preprocessing == "densenet121":
        from keras.applications import densenet

        return densenet.preprocess_input(array.copy())
    if preprocessing in {"", "none"}:
        return array
    raise ValueError(f"Unsupported preprocessing mode: {preprocessing}")


def _decode_image(content: bytes, image_size: int) -> np.ndarray:
    import numpy as np

    try:
        with Image.open(BytesIO(content)) as source:
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail="Image dimensions are too large.",
                )
            image = ImageOps.exif_transpose(source).convert("RGB")
            # Match train.py's tf.image.resize(BILINEAR, antialias=True) exactly;
            # LANCZOS changed pixels between training and serving.
            image = image.resize((image_size, image_size), Image.Resampling.BILINEAR)
            array = np.asarray(image, dtype=np.float32)
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Upload a valid JPEG, PNG, WEBP or BMP image.",
        ) from exc

    if array.ndim != 3 or array.shape[2] != 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image must contain three RGB channels.",
        )
    return array


@app.get("/", include_in_schema=False)
def root() -> dict[str, str]:
    return {
        "service": "Smart Food Storage AI Service",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health",
        "predict": "/predict",
        "metrics": "/metrics",
        "results": "/results/",
    }


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Check whether model and report artefacts are available."""
    champion_name: str | None = None
    if CHAMPION_METADATA_PATH.exists():
        try:
            metadata = _read_json(CHAMPION_METADATA_PATH)
            if isinstance(metadata, dict):
                champion_name = metadata.get("champion_model")
        except (OSError, json.JSONDecodeError):
            logger.warning("Could not read champion metadata.", exc_info=True)

    model_present = CHAMPION_MODEL_PATH.exists()
    names_present = CLASS_NAMES_PATH.exists()
    report_present = BENCHMARK_REPORT_PATH.exists()
    ready = model_present and names_present
    loaded = load_runtime.cache_info().currsize > 0
    return HealthResponse(
        status="ok" if ready else "degraded",
        model_artifact_present=model_present,
        class_names_present=names_present,
        benchmark_report_present=report_present,
        model_loaded=loaded,
        champion_model=champion_name,
        version="1.0.0",
        ready=ready,
        phase="serving" if loaded else "warming_up",
        detail=(
            "Artefacts are present; TensorFlow loads on the first prediction."
            if ready
            else "Model artefacts are missing. Run train-full.cmd to create them."
        ),
    )


@app.get("/classes")
def classes() -> dict[str, Any]:
    """List the foods the champion model was trained to recognise."""
    if not CLASS_NAMES_PATH.exists():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="class_names.json is unavailable. Run train.py first.",
        )
    try:
        names = _read_json(CLASS_NAMES_PATH)
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="class_names.json is unreadable.",
        ) from exc
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="class_names.json is malformed.",
        )
    return {
        "classes": names,
        "count": len(names),
        "confidence_threshold": CONFIDENCE_THRESHOLD,
        "margin_threshold": MARGIN_THRESHOLD,
        "min_match_confidence": MIN_MATCH_CONFIDENCE,
    }


@app.post("/predict", response_model=PredictionResponse)
def predict(file: UploadFile = File(...)) -> PredictionResponse:
    """Classify one uploaded food image with the champion model.

    This is deliberately a synchronous handler. Starlette runs it in its worker
    threadpool, so the multi-minute TensorFlow cold start and inference never
    block ``/health``, ``/metrics`` or report downloads in the event loop.
    """
    if file.content_type and file.content_type.lower() not in SUPPORTED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported content type: {file.content_type}",
        )

    # UploadFile.read()/close() are async helpers even in a sync endpoint; use
    # the underlying spooled binary file so Starlette can run us in a thread.
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    file.file.close()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded file is empty.",
        )
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Image exceeds the 10 MB upload limit.",
        )

    try:
        runtime = load_runtime()
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        # TensorFlow needs roughly 1-1.5 GB of commit charge just to import.
        # Windows may raise TypeError/ImportError instead of MemoryError when
        # protobuf cannot build its descriptor pool, so inspect the message too.
        # lru_cache does not cache exceptions, so a later request can succeed
        # once memory is available.
        if _is_memory_error(exc):
            logger.error("Not enough memory to load TensorFlow: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=MODEL_MEMORY_DETAIL,
            ) from exc
        logger.exception("Failed to load the champion model.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The champion model could not be loaded.",
        ) from exc

    import numpy as np

    image = _decode_image(content, runtime.image_size)
    try:
        prepared = _preprocess(image, runtime.preprocessing)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Preprocessing failed for mode %r.", runtime.preprocessing)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Image preprocessing failed for the loaded champion.",
        ) from exc
    batch = np.expand_dims(prepared, axis=0)

    try:
        with runtime.lock:
            probabilities = np.asarray(
                runtime.model.predict(batch, verbose=0),
                dtype=np.float64,
            )[0]
    except Exception as exc:
        logger.exception("Inference failed.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Inference failed.",
        ) from exc

    if probabilities.shape[0] != len(runtime.class_names):
        logger.error(
            "Class count mismatch: model outputs %d, class_names has %d.",
            probabilities.shape[0],
            len(runtime.class_names),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Model output does not match class_names.json.",
        )

    probabilities = np.clip(probabilities, 0.0, 1.0)
    # Expose every trained class, not only the top five. The UI uses this to show
    # what the model saw across the whole dataset, while top_predictions stays
    # as the compact, backward-compatible summary.
    all_predictions = [
        TopPrediction(
            food=runtime.class_names[int(index)],
            confidence=round(float(probabilities[index]), 6),
        )
        for index in np.argsort(probabilities)[::-1]
    ]
    top_predictions = all_predictions[:5]
    champion_name = str(
        runtime.metadata.get("champion_model")
        or runtime.metadata.get("champion_key")
        or "Champion Model"
    )

    top = top_predictions[0]
    runner_up = top_predictions[1]
    margin = top.confidence - runner_up.confidence

    if top.confidence >= CONFIDENCE_THRESHOLD and margin >= MARGIN_THRESHOLD:
        decision = "known"
        message = (
            f"Best match: {top.food} ({top.confidence * 100:.1f}% confidence, "
            f"{margin * 100:.1f} points ahead of {runner_up.food}). "
            "The model is fairly sure this is a trained food class — confirm before adding it."
        )
    elif top.confidence >= MIN_MATCH_CONFIDENCE and margin >= MIN_MATCH_MARGIN:
        decision = "best_match"
        message = (
            f"Closest trained class: {top.food} ({top.confidence * 100:.1f}% confidence). "
            "This is only a best guess — the model is not certain. "
            "Try a clearer, well-lit photo of a single item before adding it to inventory."
        )
    else:
        decision = "unknown"
        message = (
            "I cannot tell which trained food this is: the scores are almost even across "
            "classes. It may be outside the dataset or the photo may be too unclear. "
            f"Closest label is {top.food} at only {top.confidence * 100:.1f}%."
        )

    return PredictionResponse(
        food=top.food,
        confidence=top.confidence,
        champion_model=champion_name,
        image_size=runtime.image_size,
        top_predictions=top_predictions,
        all_predictions=all_predictions,
        known=decision == "known",
        decision=decision,
        confidence_threshold=CONFIDENCE_THRESHOLD,
        margin_threshold=MARGIN_THRESHOLD,
        min_match_confidence=MIN_MATCH_CONFIDENCE,
        min_match_margin=MIN_MATCH_MARGIN,
        message=message,
    )


@app.get("/metrics")
def metrics(request: Request) -> dict[str, Any]:
    """Return benchmark metrics plus absolute static chart URLs."""
    if not BENCHMARK_REPORT_PATH.exists():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="benchmark_report.json is unavailable. Run train.py first.",
        )

    try:
        report = _read_json(BENCHMARK_REPORT_PATH)
    except (OSError, json.JSONDecodeError) as exc:
        logger.exception("Could not read benchmark report.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Benchmark report is unreadable.",
        ) from exc

    champion_metadata: dict[str, Any] = {}
    if CHAMPION_METADATA_PATH.exists():
        try:
            raw_metadata = _read_json(CHAMPION_METADATA_PATH)
            if isinstance(raw_metadata, dict):
                champion_metadata = raw_metadata
        except (OSError, json.JSONDecodeError):
            logger.warning("Champion metadata is unreadable.", exc_info=True)

    base_url = str(request.base_url).rstrip("/")
    charts = {
        name: f"{base_url}/results/{filename}"
        for name, filename in CHART_FILENAMES.items()
    }
    tables = {
        name: f"{base_url}/results/{filename}"
        for name, filename in TABLE_FILENAMES.items()
        if (RESULTS_DIR / filename).exists()
    }
    return {
        "report": report,
        "champion": champion_metadata,
        "charts": charts,
        "tables": tables,
    }


def _port_in_use(host: str, port: int) -> bool:
    """Return True when a bind attempt fails because the port is occupied."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return True
        return False


def _listening_pids(port: int) -> set[int]:
    """Find Windows PIDs listening on ``port`` (empty set on other systems)."""
    if os.name != "nt":
        return set()
    try:
        result = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    pids: set[int] = set()
    for line in result.stdout.splitlines():
        parts = line.split()
        if (
            len(parts) >= 5
            and parts[0].lower() == "tcp"
            and parts[3].upper() == "LISTENING"
            and parts[1].endswith(f":{port}")
        ):
            try:
                pids.add(int(parts[4]))
            except ValueError:
                continue
    return pids


def _is_freshguard_process(pid: int) -> bool:
    """Only clear stale Django/AI listeners, never an unrelated program."""
    if os.name != "nt":
        return False
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}').CommandLine",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    command = result.stdout.lower()
    return "python" in command and ("api.py" in command or "manage.py" in command)


def _clear_stale_port(port: int) -> int:
    """Stop old FreshGuard listeners on ``port``; return how many were stopped."""
    cleared = 0
    for pid in _listening_pids(port):
        if not _is_freshguard_process(pid):
            continue
        try:
            result = subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0:
            cleared += 1
    return cleared


if __name__ == "__main__":
    import uvicorn

    host, port = "0.0.0.0", 8001
    if _port_in_use(host, port):
        print(
            f"[SETUP] Port {port} is already in use. Checking for a stale FreshGuard process...",
            flush=True,
        )
        cleared = _clear_stale_port(port)
        time.sleep(1)
        if _port_in_use(host, port):
            print(f"[ERROR] Port {port} is still in use by another program.", file=sys.stderr, flush=True)
            print(
                "        Run start-ai.cmd (it clears stale FreshGuard services), or stop the",
                file=sys.stderr,
                flush=True,
            )
            print(
                f"        listener with:  netstat -ano | findstr :{port}",
                file=sys.stderr,
                flush=True,
            )
            raise SystemExit(1)
        if cleared:
            print(f"[SETUP] Stopped {cleared} stale FreshGuard process(es).", flush=True)

    print(f"[AI] health endpoint live on http://{host}:{port}/health", flush=True)
    uvicorn.run("api:app", host=host, port=port, reload=False)
