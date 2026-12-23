/** Shared API types mirroring the Django REST Framework serializers. */

export type Role = "ADMIN" | "CUSTOMER";

export interface User {
  id: number;
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  display_name: string;
  role: Role;
  is_admin: boolean;
  is_active: boolean;
  date_joined: string;
  last_login: string | null;
}

export interface AuthSession {
  access: string;
  refresh: string;
  user: User;
}

export interface Device {
  id: number;
  device_uid: string;
  name: string;
  owner: number;
  owner_username: string;
  api_key: string;
  is_online: boolean;
  created_at: string;
}

export type StorageLocation = "Fridge" | "Freezer" | "Pantry";
export type FreshnessStatus = "fresh" | "expiring_soon" | "expired";

export interface FoodItem {
  id: number;
  device: number | null;
  device_name: string | null;
  device_uid: string | null;
  added_by: number | null;
  added_by_username: string | null;
  name: string;
  category: string;
  quantity: number;
  expiry_date: string;
  storage_location: StorageLocation;
  /** Path to the uploaded photo, when one was saved with the item. */
  image: string | null;
  /** Absolute URL used to display the uploaded photo. */
  image_url: string | null;
  freshness_status: FreshnessStatus;
  days_until_expiry: number;
  added_at: string;
}

export interface StorageSuggestion {
  food: string;
  category: string;
  storage_location: StorageLocation;
  shelf_life_days: number;
  suggested_expiry_date: string;
  tip: string;
  disclaimer: string;
}

export interface SensorLog {
  id: number;
  device: number;
  device_name: string;
  device_uid: string;
  temperature: string;
  humidity: string;
  air_quality: string | null;
  timestamp: string;
}

export type ChatLanguage = "en" | "fr" | "rw" | "sw";

export interface ChatMessage {
  id: number;
  user: number;
  username: string;
  user_message: string;
  bot_response: string;
  language: ChatLanguage;
  timestamp: string;
}

export interface AnalyticsSummary {
  scope: "admin" | "customer";
  total_devices: number;
  online_devices: number;
  total_food_items: number;
  fresh_items: number;
  expiring_soon_items: number;
  expired_items: number;
  latest_sensor: SensorLog | null;
  users?: {
    total: number;
    admins: number;
    customers: number;
  };
}

export interface DeviceSummary {
  total_devices: number;
  online_devices: number;
  offline_devices: number;
}

export interface SplitMetrics {
  loss: number | null;
  accuracy: number;
  precision_macro: number;
  recall_macro: number;
  f1_macro: number;
  precision_weighted: number;
  recall_weighted: number;
  f1_weighted: number;
  roc_auc_macro: number | null;
  classification_report: Record<string, unknown>;
}

export interface AlgorithmResult {
  key: string;
  display_name: string;
  transfer_learning: boolean;
  parameters: number;
  training_seconds: number;
  history: Record<string, number[]>;
  train: SplitMetrics;
  validation: SplitMetrics;
  test: SplitMetrics;
}

export interface BenchmarkReport {
  generated_at: string;
  service: string;
  dataset: {
    root: string;
    layout: string;
    class_count: number;
    valid_images: number;
    skipped_duplicate_images: number;
    image_size: number;
    split: {
      mode: string;
      actual_counts?: Record<string, number>;
      counts?: Record<string, number>;
      [key: string]: unknown;
    };
    [key: string]: unknown;
  };
  training_config: {
    epochs: number;
    fine_tune_epochs: number;
    batch_size: number;
    learning_rate: number;
    seed: number;
    smoke_run: boolean;
    max_samples_per_class: number | null;
    total_training_seconds: number;
    [key: string]: unknown;
  };
  algorithms: Record<string, AlgorithmResult>;
  champion: {
    key: string;
    display_name: string;
    selection_metric: string;
    test: SplitMetrics;
    per_class_roc_auc: Record<string, number | null>;
  };
  artifacts: Record<string, string>;
}

export interface ChampionMetadata {
  champion_key: string;
  champion_model: string;
  image_size: number;
  num_classes: number;
  preprocessing: string;
  trained_at: string;
  smoke_run: boolean;
  test_metrics: SplitMetrics;
  all_model_test_metrics: Record<string, SplitMetrics>;
  [key: string]: unknown;
}

export interface AiMetricsResponse {
  report: BenchmarkReport;
  champion: ChampionMetadata;
  charts: Record<string, string>;
  tables: Record<string, string>;
}

export interface TopPrediction {
  food: string;
  confidence: number;
}

export interface PredictionResult {
  /** Always the highest-scoring class name, even on a low-confidence match. */
  food: string;
  confidence: number;
  champion_model: string;
  image_size: number;
  top_predictions: TopPrediction[];
  /** Every trained class ranked by confidence; falls back to top_predictions on older services. */
  all_predictions?: TopPrediction[];
  /** True only when calibrated confidence AND margin clear the accepted threshold. */
  known: boolean;
  /** known | best_match | unknown — drives the honest result badge. */
  decision: "known" | "best_match" | "unknown";
  confidence_threshold: number;
  margin_threshold: number;
  min_match_confidence?: number;
  min_match_margin?: number;
  message: string;
}

export interface AiClasses {
  classes: string[];
  count: number;
  confidence_threshold: number;
  margin_threshold: number;
  min_match_confidence: number;
}

export interface AiHealth {
  status: string;
  model_artifact_present: boolean;
  class_names_present: boolean;
  benchmark_report_present: boolean;
  model_loaded: boolean;
  champion_model: string | null;
  version: string;
  ready: boolean;
  phase: "serving" | "warming_up" | string;
  detail: string;
}

export type FieldErrors = Record<string, string[] | string>;

export interface RegisterPayload {
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  password: string;
  password_confirm: string;
}

export interface FoodPayload {
  device: number | null;
  name: string;
  category: string;
  quantity: number;
  expiry_date: string;
  storage_location: StorageLocation;
}

export interface SensorPayload {
  device: number;
  temperature: number;
  humidity: number;
  air_quality: number | null;
  timestamp?: string;
}
