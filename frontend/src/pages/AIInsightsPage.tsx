import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { Link } from "react-router-dom";

import { api, errorMessage } from "../api/client";
import { config } from "../config";
import { Icon } from "../components/Icon";
import { useAuth } from "../auth/AuthContext";
import {
  Badge,
  Card,
  EmptyState,
  ErrorBanner,
  Notice,
  PageHeader,
  Spinner,
  StatCard,
} from "../components/ui";
import { useToast } from "../components/ToastProvider";
import { useAsync } from "../hooks/useAsync";
import { compactNumber, duration, formatDate, formatDateTime, percent } from "../utils/format";
import type {
  AiHealth,
  Device,
  FoodItem,
  PredictionResult,
  StorageSuggestion,
} from "../types";

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const PREDICT_TIMEOUT_MS = 180_000;
const ALLOWED_IMAGE_TYPES = new Set([
  "image/jpeg",
  "image/jpg",
  "image/png",
  "image/webp",
  "image/bmp",
]);

const CHART_LABELS: Record<string, string> = {
  model_comparison: "Model comparison",
  training_history: "Training history",
  confusion_matrix: "Confusion matrix",
  roc_auc_curves: "ROC-AUC curves",
};

const TABLE_LABELS: Record<string, string> = {
  model_comparison_csv: "Model comparison CSV",
  confusion_matrix_csv: "Confusion matrix CSV",
  per_class_metrics_csv: "Per-class metrics CSV",
};

function validationMessage(file: File): string | null {
  // An empty MIME type is allowed: the browser sometimes omits it, and the
  // server validates the actual decoded bytes rather than trusting the header.
  if (file.type && !ALLOWED_IMAGE_TYPES.has(file.type.toLowerCase())) {
    return "Choose a JPEG, PNG, WEBP or BMP image.";
  }
  if (file.size > MAX_UPLOAD_BYTES) return "Images must be 10 MB or smaller.";
  return null;
}

export function AIInsightsPage() {
  const { user } = useAuth();
  const healthLoader = useCallback(() => api.ai.health(), []);
  const {
    data: health,
    error: healthError,
    loading: healthLoading,
    reload: reloadHealth,
  } = useAsync<AiHealth>(healthLoader);

  const metricsLoader = useCallback(() => api.ai.metrics(), []);
  const { data: metrics, error: metricsError, loading: metricsLoading, reload: reloadMetrics } =
    useAsync(metricsLoader);

  const classesLoader = useCallback(() => api.ai.classes(), []);
  const { data: supportedClasses } = useAsync(classesLoader);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [predicting, setPredicting] = useState(false);
  const [prediction, setPrediction] = useState<PredictionResult | null>(null);
  const [predictError, setPredictError] = useState<string | null>(null);
  const [showAllClasses, setShowAllClasses] = useState(true);
  const [storageGuide, setStorageGuide] = useState<StorageSuggestion | null>(null);
  const [guideLoading, setGuideLoading] = useState(false);
  const [guideError, setGuideError] = useState<string | null>(null);
  const [quantity, setQuantity] = useState(1);
  const [savingToInventory, setSavingToInventory] = useState(false);
  const [savedItem, setSavedItem] = useState<FoodItem | null>(null);
  const devicesLoader = useCallback(() => api.devices.list(), []);
  const {
    data: devices,
    error: devicesError,
    loading: devicesLoading,
    reload: reloadDevices,
  } = useAsync<Device[]>(devicesLoader);
  const { notify } = useToast();
  const inputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  // A fresh service ranks all trained classes; older ones only return the top
  // five. Falling back keeps this page working during a rolling restart.
  const rankedPredictions =
    prediction?.all_predictions?.length
      ? prediction.all_predictions
      : prediction?.top_predictions ?? [];

  useEffect(() => {
    if (!file) {
      setPreview(null);
      return;
    }
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  useEffect(() => () => abortRef.current?.abort(), []);

  // The AI service can still be warming up when this page opens (TensorFlow's
  // first import is slow). Recover automatically, but back off from 5s to 80s
  // so a permanently down service does not spam requests every few seconds.
  // Keyed on health/loading rather than the error string because useAsync
  // clears the error while a retry is in flight.
  const retryCountRef = useRef(0);
  useEffect(() => {
    if (health) {
      retryCountRef.current = 0;
      return;
    }
    if (healthLoading) return;

    let active = true;
    let timer: number;
    const schedule = () => {
      const delay = Math.min(5_000 * 2 ** Math.min(retryCountRef.current, 4), 80_000);
      timer = window.setTimeout(() => {
        if (!active) return;
        retryCountRef.current += 1;
        void reloadHealth();
        schedule();
      }, delay);
    };
    schedule();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [health, healthLoading, reloadHealth]);

  const modelRows = useMemo(() => {
    if (!metrics) return [];
    return Object.values(metrics.report.algorithms).sort(
      (a, b) => b.test.f1_macro - a.test.f1_macro,
    );
  }, [metrics]);

  const championKey = metrics?.report.champion.key;

  function selectFile(next: File | null) {
    abortRef.current?.abort();
    abortRef.current = null;
    setPredicting(false);
    setPrediction(null);
    setPredictError(null);
    setStorageGuide(null);
    setGuideError(null);
    setSavedItem(null);
    setQuantity(1);
    // Resetting the native input lets the same file be picked again after Clear.
    if (inputRef.current) inputRef.current.value = "";
    if (!next) {
      setFile(null);
      return;
    }
    const problem = validationMessage(next);
    if (problem) {
      setPredictError(problem);
      return;
    }
    setFile(next);
  }

  function handleInput(event: ChangeEvent<HTMLInputElement>) {
    selectFile(event.target.files?.[0] ?? null);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    selectFile(event.dataTransfer.files?.[0] ?? null);
  }

  async function handlePredict() {
    if (!file) return;
    const controller = new AbortController();
    abortRef.current = controller;
    const timer = window.setTimeout(() => controller.abort(), PREDICT_TIMEOUT_MS);
    setPredicting(true);
    setPredictError(null);
    setStorageGuide(null);
    setGuideError(null);
    setSavedItem(null);
    try {
      const result = await api.ai.predict(file, controller.signal);
      setPrediction(result);
      // Always look up storage/expiry for the top-ranked trained class so the
      // photo can be saved to inventory. For uncertain results this is only a
      // best guess — the UI warns the user to confirm before saving.
      setGuideLoading(true);
      try {
        setStorageGuide(await api.food.storageGuide(result.food));
      } catch (guideErr) {
        // Unknown/untrained top labels won't have a guide; that's fine.
        setGuideError(errorMessage(guideErr));
      } finally {
        setGuideLoading(false);
      }
    } catch (caught) {
      setPredictError(errorMessage(caught));
    } finally {
      window.clearTimeout(timer);
      abortRef.current = null;
      setPredicting(false);
    }
  }

  function cancelPredict() {
    abortRef.current?.abort();
  }

  async function handleSaveToInventory() {
    if (!file || !prediction || !storageGuide) return;
    const device = devices?.[0];
    setSavingToInventory(true);
    setGuideError(null);
    try {
      const item = await api.food.createWithImage(
        {
          device: device?.id ?? null,
          name: storageGuide.food,
          category: storageGuide.category,
          quantity,
          expiry_date: storageGuide.suggested_expiry_date,
          storage_location: storageGuide.storage_location,
        },
        file,
      );
      setSavedItem(item);
      const ownerLabel = user?.username ? `${user.username}'s` : "your";
      notify(`${storageGuide.food} and its photo were saved to ${ownerLabel} inventory.`);
    } catch (caught) {
      setGuideError(errorMessage(caught));
    } finally {
      setSavingToInventory(false);
    }
  }

  const champion = metrics?.report.champion;
  const championMeta = metrics?.champion;

  return (
    <>
      <PageHeader
        title="AI insights"
        subtitle="Food-image recognition benchmark, champion model metrics and downloadable reports."
        actions={
          <>
            <button type="button" className="btn btn-ghost" onClick={reloadHealth} disabled={healthLoading}>
              <Icon name="refresh" size={17} />
              Recheck service
            </button>
            <button type="button" className="btn btn-ghost" onClick={reloadMetrics} disabled={metricsLoading}>
              <Icon name="refresh" size={17} />
              Reload metrics
            </button>
          </>
        }
      />

      <div className="ai-status-strip">
        <div
          className={`ai-status ${
            health?.status === "ok"
              ? "is-online"
              : health?.status === "degraded"
                ? "is-degraded"
                : healthLoading || healthError
                  ? "is-starting"
                  : "is-offline"
          }`}
        >
          <span className="status-dot" />
          <div>
            <strong>
              {healthLoading
                ? "Checking the AI service…"
                : health?.status === "ok"
                  ? "AI service online"
                  : health?.status === "degraded"
                    ? "AI service needs setup"
                    : healthError
                      ? "AI service starting…"
                      : "AI service unavailable"}
            </strong>
            <small>
              {health
                ? `${health.detail || health.champion_model || "AI service"} · v${health.version} · model ${
                    health.model_artifact_present ? "present" : "missing"
                  } · ${health.model_loaded ? "loaded" : "loads on first upload"}`
                : healthError
                  ? "Waiting for the AI service; retrying automatically with backoff."
                  : `Contacting ${config.aiBaseUrl}`}
            </small>
          </div>
        </div>
        <div className="ai-status-checks">
          <span className={health?.model_artifact_present ? "ok" : "bad"}>
            <Icon name={health?.model_artifact_present ? "check" : "close"} size={14} /> Model artifact
          </span>
          <span className={health?.class_names_present ? "ok" : "bad"}>
            <Icon name={health?.class_names_present ? "check" : "close"} size={14} /> Class names
          </span>
          <span className={health?.benchmark_report_present ? "ok" : "bad"}>
            <Icon name={health?.benchmark_report_present ? "check" : "close"} size={14} /> Benchmark report
          </span>
        </div>
      </div>

      {healthError && !health && (
        <Notice tone="warning" icon="alert">
          The AI service at <code>{config.aiBaseUrl}</code> is still starting or was stopped. Running{" "}
          <code>start-all.cmd</code> starts and supervises it with the backend; this page retries
          automatically with backoff (5 seconds up to 80 seconds).
        </Notice>
      )}

      {metricsError && <ErrorBanner message={metricsError} onRetry={reloadMetrics} />}

          <div className="predict-layout">
            <Card
              title="Identify a food image"
              subtitle={
                champion
                  ? `Champion ${champion.display_name} · ${championMeta?.image_size ?? 180}px input`
                  : `Loading champion metadata · ${championMeta?.image_size ?? 180}px input`
              }
            >
              {predictError && (
                <ErrorBanner
                  message={predictError}
                  onRetry={file !== null && !predicting ? handlePredict : undefined}
                />
              )}
              {predictError && /memory|page file/i.test(predictError) && (
                <Notice tone="warning" icon="alert">
                  This is the computer’s memory limit, not a problem with your image. Close other
                  applications or raise the Windows page file, then retry.
                </Notice>
              )}

              <div
                className={`drop-zone ${dragging ? "is-dragging" : ""} ${preview ? "has-preview" : ""}`}
                onDragOver={(event) => {
                  event.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={handleDrop}
                onClick={() => inputRef.current?.click()}
                role="button"
                tabIndex={0}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") inputRef.current?.click();
                }}
              >
                {preview ? (
                  <img src={preview} alt="Selected food" className="predict-preview" />
                ) : (
                  <>
                    <span className="drop-icon">
                      <Icon name="camera" size={26} />
                    </span>
                    <strong>Drop a food photo here</strong>
                    <p>or click to choose a JPEG, PNG, WEBP or BMP image up to 10 MB.</p>
                  </>
                )}
              </div>
              <input
                ref={inputRef}
                type="file"
                accept="image/jpeg,image/jpg,image/png,image/webp,image/bmp"
                onChange={handleInput}
                hidden
              />
              {supportedClasses?.classes?.length ? (
                <p className="trained-classes-hint">
                  <strong>Trained classes ({supportedClasses.count}):</strong>{" "}
                  {supportedClasses.classes.join(" · ")}
                </p>
              ) : null}

              <div className="predict-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={handlePredict}
                  disabled={!file || predicting}
                >
                  {predicting ? <Spinner size={15} /> : <Icon name="sparkles" size={16} />}
                  {predicting ? "Analysing image…" : "Identify food"}
                </button>
                {predicting && (
                  <button type="button" className="btn btn-ghost" onClick={cancelPredict}>
                    <Icon name="close" size={16} />
                    Cancel
                  </button>
                )}
                {file && (
                  <button
                    type="button"
                    className="btn btn-ghost"
                    onClick={() => selectFile(null)}
                    disabled={predicting}
                  >
                    <Icon name="close" size={16} />
                    Clear
                  </button>
                )}
              </div>

              {prediction ? (
                <div className="prediction-result">
                  <div
                    className={`prediction-hero ${
                      prediction.decision === "known" ? "" : "is-unknown"
                    }`}
                  >
                    <span className="prediction-icon">
                      <Icon
                        name={prediction.decision === "known" ? "check" : "sparkles"}
                        size={22}
                      />
                    </span>
                    <div>
                      <span className="eyebrow">
                        {prediction.decision === "known"
                          ? "Closest trained class"
                          : prediction.decision === "best_match"
                            ? "Best guess — not certain"
                            : "Closest label (not reliable)"}
                      </span>
                      <h3>{prediction.food}</h3>
                      <p>{prediction.message}</p>
                    </div>
                  </div>

                  <div className="prediction-meta">
                    <Badge
                      tone={
                        prediction.decision === "known"
                          ? "success"
                          : prediction.decision === "best_match"
                            ? "warning"
                            : "neutral"
                      }
                    >
                      {prediction.decision === "known"
                        ? "Known food class"
                        : prediction.decision === "best_match"
                          ? "Best match only"
                          : "Uncertain"}
                    </Badge>
                    <span>
                      {percent(prediction.confidence, 1)} top score ·{" "}
                      {percent(prediction.confidence_threshold, 0)} known threshold ·{" "}
                      {percent(prediction.margin_threshold, 0)} lead required
                    </span>
                  </div>

                  <div className="probability-heading">
                    <strong>
                      All {rankedPredictions.length} trained classes, ranked by confidence
                    </strong>
                    {rankedPredictions.length > 5 && (
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() => setShowAllClasses((value) => !value)}
                      >
                        {showAllClasses
                          ? "Show top 5"
                          : `Show all ${rankedPredictions.length}`}
                      </button>
                    )}
                  </div>
                  <p className="probability-caption">
                    Rank 1 is the model&apos;s best guess. Percentages are confidence across
                    the {rankedPredictions.length} foods FreshGuard was trained on only — not
                    a real-world probability. Lower-ranked foods are still trained classes.
                  </p>
                  <ul className={`probability-list ${showAllClasses ? "is-full" : ""}`}>
                    {(showAllClasses
                      ? rankedPredictions
                      : rankedPredictions.slice(0, 5)
                    ).map((entry, index) => (
                      <li key={entry.food} className={index === 0 ? "is-top" : undefined}>
                        <span className="probability-rank">{index + 1}</span>
                        <span className="probability-label">{entry.food}</span>
                        <span className="probability-track">
                          <span style={{ width: `${Math.max(entry.confidence * 100, 1)}%` }} />
                        </span>
                        <strong>{percent(entry.confidence, 1)}</strong>
                      </li>
                    ))}
                  </ul>

                  {prediction.decision === "known" && (
                    <Notice tone="info" icon="info">
                      The model is fairly confident, but confidence is not proof. Confirm the item
                      visually before adding it to inventory.
                    </Notice>
                  )}
                  {prediction.decision === "best_match" && (
                    <Notice tone="warning" icon="alert">
                      This is only the closest of the{" "}
                      {supportedClasses?.count
                        ? `${supportedClasses.count} trained`
                        : "trained"} classes —
                      the current model is not certain. Check the photo before using this name.
                    </Notice>
                  )}
                  {prediction.decision === "unknown" && (
                    <Notice tone="warning" icon="alert">
                      All {rankedPredictions.length} trained foods were checked and ranked below, but no
                      class met the confidence threshold — so this result is uncertain, not “untrained”.
                      If your photo is one of the trained foods (for example onion), try a clear, well-lit,
                      close-up image. You can still save the top-ranked guess if it looks correct.
                    </Notice>
                  )}

                  {(prediction.decision !== "unknown" || storageGuide) && (
                    <div className="inventory-suggestion">
                      <div className="inventory-suggestion-head">
                        <strong>
                          Save this photo to {user?.username ? `${user.username}'s` : "your"} inventory
                        </strong>
                        {savedItem ? (
                          <Badge tone="success">Saved</Badge>
                        ) : prediction.decision === "unknown" ? (
                          <Badge tone="warning">Best guess</Badge>
                        ) : (
                          <Badge tone="info">Estimated</Badge>
                        )}
                      </div>
                      {prediction.decision === "unknown" && (
                        <p className="inventory-suggestion-note">
                          The model is uncertain. Only save this if you can confirm it is{" "}
                          <strong>{prediction.food}</strong>.
                        </p>
                      )}

                      {guideLoading ? (
                        <p className="inventory-suggestion-note">Working out storage and expiry…</p>
                      ) : guideError ? (
                        <Notice tone="warning" icon="alert">
                          {guideError}
                        </Notice>
                      ) : storageGuide ? (
                        <>
                          <dl className="detail-grid">
                            <div>
                              <dt>Store in</dt>
                              <dd>{storageGuide.storage_location}</dd>
                            </div>
                            <div>
                              <dt>Use by (estimate)</dt>
                              <dd>{formatDate(storageGuide.suggested_expiry_date)}</dd>
                            </div>
                            <div>
                              <dt>Category</dt>
                              <dd>{storageGuide.category}</dd>
                            </div>
                            <div>
                              <dt>Quantity</dt>
                              <dd>
                                <input
                                  type="number"
                                  min={1}
                                  max={10000}
                                  value={quantity}
                                  aria-label="Quantity"
                                  onChange={(event) =>
                                    setQuantity(Math.max(1, Number(event.target.value) || 1))
                                  }
                                />
                              </dd>
                            </div>
                          </dl>
                          <p className="inventory-suggestion-tip">{storageGuide.tip}</p>
                          <p className="inventory-suggestion-note">{storageGuide.disclaimer}</p>
                          {savedItem ? (
                            <Link to="/inventory" className="btn btn-secondary btn-block btn-sm">
                              View in inventory
                            </Link>
                          ) : devicesError ? (
                            <ErrorBanner message={devicesError} onRetry={reloadDevices} />
                          ) : devicesLoading ? (
                            <p className="inventory-suggestion-note">Checking your registered fridges…</p>
                          ) : !devices?.length ? (
                            <>
                              <Notice tone="info" icon="box">
                                This will be saved to your account inventory without a fridge. You can{" "}
                                <Link to="/devices" className="link-inline">
                                  register a fridge <Icon name="arrowRight" size={14} />
                                </Link>{" "}
                                whenever you are ready.
                              </Notice>
                              <button
                                type="button"
                                className="btn btn-primary btn-block btn-sm"
                                disabled={savingToInventory}
                                onClick={handleSaveToInventory}
                              >
                                <Icon name="plus" size={16} />
                                {savingToInventory
                                  ? "Saving photo…"
                                  : `Save ${storageGuide.food} + photo to inventory`}
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              className="btn btn-primary btn-block btn-sm"
                              disabled={savingToInventory}
                              onClick={handleSaveToInventory}
                            >
                              <Icon name="plus" size={16} />
                              {savingToInventory
                                ? "Saving photo…"
                                : `Save ${storageGuide.food} + photo to inventory`}
                            </button>
                          )}
                        </>
                      ) : (
                        <p className="inventory-suggestion-note">
                          No storage suggestion is available for this food.
                        </p>
                      )}
                    </div>
                  )}
                </div>
              ) : (
                <EmptyState
                  icon="image"
                  title="No image analysed yet"
                  description="Upload a photo to see every trained class ranked by confidence."
                />
              )}
            </Card>

            {metrics && champion && (
              <div className="stack">
                <Card title="Champion at a glance" subtitle={championMeta?.champion_model}>
                <dl className="detail-grid">
                  <div>
                    <dt>Preprocessing</dt>
                    <dd>{championMeta?.preprocessing ?? "—"}</dd>
                  </div>
                  <div>
                    <dt>Input size</dt>
                    <dd>{championMeta?.image_size ?? "—"} × {championMeta?.image_size ?? "—"}</dd>
                  </div>
                  <div>
                    <dt>Classes</dt>
                    <dd>{championMeta?.num_classes ?? metrics.report.dataset.class_count}</dd>
                  </div>
                  <div>
                    <dt>Trained</dt>
                    <dd>{formatDateTime(championMeta?.trained_at)}</dd>
                  </div>
                  <div>
                    <dt>Precision (macro)</dt>
                    <dd>{percent(champion.test.precision_macro)}</dd>
                  </div>
                  <div>
                    <dt>Recall (macro)</dt>
                    <dd>{percent(champion.test.recall_macro)}</dd>
                  </div>
                  <div>
                    <dt>Weighted F1</dt>
                    <dd>{percent(champion.test.f1_weighted)}</dd>
                  </div>
                  <div>
                    <dt>Test loss</dt>
                    <dd>{champion.test.loss === null ? "—" : champion.test.loss.toFixed(3)}</dd>
                  </div>
                </dl>
              </Card>

              <Card title="Dataset profile" subtitle="What the benchmark actually saw">
                <dl className="detail-grid">
                  <div>
                    <dt>Images</dt>
                    <dd>{metrics.report.dataset.valid_images}</dd>
                  </div>
                  <div>
                    <dt>Duplicates skipped</dt>
                    <dd>{metrics.report.dataset.skipped_duplicate_images}</dd>
                  </div>
                  <div>
                    <dt>Split mode</dt>
                    <dd>{metrics.report.dataset.split.mode}</dd>
                  </div>
                  <div>
                    <dt>Image size</dt>
                    <dd>{metrics.report.dataset.image_size}px</dd>
                  </div>
                  <div>
                    <dt>Batch size</dt>
                    <dd>{metrics.report.training_config.batch_size}</dd>
                  </div>
                  <div>
                    <dt>Training time</dt>
                    <dd>{duration(metrics.report.training_config.total_training_seconds)}</dd>
                  </div>
                </dl>
              </Card>

              <Card title="Supported foods" subtitle="The model only classifies these items">
                {supportedClasses?.classes?.length ? (
                  <div className="chip-row">
                    {supportedClasses.classes.map((name) => (
                      <span key={name} className="chip">{name}</span>
                    ))}
                  </div>
                ) : (
                  <p className="muted small">Loading the supported food list…</p>
                )}
              </Card>

              <Card title="Download numeric results" subtitle="CSV tables from the latest run">
                {metrics.tables && Object.keys(metrics.tables).length ? (
                  <ul className="download-list">
                    {Object.entries(metrics.tables).map(([key, url]) => (
                      <li key={key}>
                        <a href={url} target="_blank" rel="noreferrer" className="download-link">
                          <span className="download-icon">
                            <Icon name="download" size={16} />
                          </span>
                          <span>
                            <strong>{TABLE_LABELS[key] ?? key}</strong>
                            <small>{url.split("/").pop()}</small>
                          </span>
                        </a>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted small">CSV tables are not available for this run.</p>
                )}
              </Card>
              </div>
            )}
          </div>

      {metricsLoading && !metrics ? (
        <div className="page-loading">
          <Spinner size={24} />
          <span>Loading benchmark metrics…</span>
        </div>
      ) : metrics && champion ? (
        <>
          <div className="stat-grid">
            <StatCard
              icon="sparkles"
              label="Champion"
              value={champion.display_name}
              hint={`Selected by ${champion.selection_metric}`}
              tone="brand"
            />
            <StatCard
              icon="check"
              label="Test accuracy"
              value={percent(champion.test.accuracy)}
              hint={`Macro-F1 ${percent(champion.test.f1_macro)}`}
              tone="success"
            />
            <StatCard
              icon="chart"
              label="Macro ROC-AUC"
              value={percent(champion.test.roc_auc_macro)}
              hint="One-vs-rest, macro average"
              tone="info"
            />
            <StatCard
              icon="box"
              label="Classes"
              value={metrics.report.dataset.class_count}
              hint={`${metrics.report.dataset.valid_images} valid images`}
              tone="warning"
            />
          </div>

          {metrics.report.training_config.smoke_run && (
            <Notice tone="info" icon="info">
              <strong>This benchmark used a reduced smoke sample.</strong> It trained for{" "}
              {metrics.report.training_config.epochs} epoch
              {metrics.report.training_config.epochs === 1 ? "" : "s"} with a per-class image cap, so
              accuracy is genuinely low. Every prediction is still labelled by certainty. Run{" "}
              <code>train-full.cmd</code> to retrain on the complete deduplicated dataset.
            </Notice>
          )}


          <Card title="Model benchmark" subtitle="Ranked by test macro-F1; the champion is highlighted">
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>Transfer learning</th>
                    <th className="align-right">Parameters</th>
                    <th className="align-right">Train time</th>
                    <th className="align-right">Test accuracy</th>
                    <th className="align-right">Macro-F1</th>
                    <th className="align-right">ROC-AUC</th>
                  </tr>
                </thead>
                <tbody>
                  {modelRows.map((row) => (
                    <tr key={row.key} className={row.key === championKey ? "row-highlight" : undefined}>
                      <td>
                        <div className="cell-primary">
                          {row.key === championKey && <Icon name="sparkles" size={15} />}
                          <strong>{row.display_name}</strong>
                          {row.key === championKey && <Badge tone="brand">Champion</Badge>}
                        </div>
                      </td>
                      <td>{row.transfer_learning ? "Yes" : "No"}</td>
                      <td className="align-right mono">{compactNumber(row.parameters)}</td>
                      <td className="align-right mono">{duration(row.training_seconds)}</td>
                      <td className="align-right mono">{percent(row.test.accuracy)}</td>
                      <td className="align-right mono">{percent(row.test.f1_macro)}</td>
                      <td className="align-right mono">{percent(row.test.roc_auc_macro)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card title="High-resolution charts" subtitle="300 DPI PNGs generated by the training pipeline">
            {metrics.charts && Object.keys(metrics.charts).length ? (
              <div className="chart-grid">
                {Object.entries(metrics.charts).map(([key, url]) => (
                  <figure key={key} className="chart-card">
                    <a href={url} target="_blank" rel="noreferrer">
                      <img src={url} alt={CHART_LABELS[key] ?? key} loading="lazy" />
                    </a>
                    <figcaption>
                      <strong>{CHART_LABELS[key] ?? key}</strong>
                      <a href={url} target="_blank" rel="noreferrer" className="link-inline">
                        Open full size <Icon name="external" size={13} />
                      </a>
                    </figcaption>
                  </figure>
                ))}
              </div>
            ) : (
              <EmptyState
                icon="chart"
                title="No charts available"
                description="Run the benchmark to generate charts in ai_service/results/."
              />
            )}
          </Card>
        </>
      ) : null}
    </>
  );
}
