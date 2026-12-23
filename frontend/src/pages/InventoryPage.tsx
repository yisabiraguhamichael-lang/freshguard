import { useCallback, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api, errorMessage } from "../api/client";
import { Icon } from "../components/Icon";
import { useToast } from "../components/ToastProvider";
import {
  Badge,
  Card,
  EmptyState,
  ErrorBanner,
  Field,
  Modal,
  Notice,
  PageHeader,
  Spinner,
  StatCard,
} from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import {
  daysLabel,
  freshnessLabel,
  freshnessTone,
  formatDate,
  todayIso,
} from "../utils/format";
import type { FoodItem, FoodPayload, StorageLocation } from "../types";

const CATEGORY_SUGGESTIONS = [
  "Fruit",
  "Vegetables",
  "Dairy",
  "Meat",
  "Seafood",
  "Bakery",
  "Beverages",
  "Frozen",
  "Leftovers",
  "Condiments",
  "Snacks",
  "Other",
];

const STORAGE_LOCATIONS: StorageLocation[] = ["Fridge", "Freezer", "Pantry"];

type StatusFilter = "" | "fresh" | "expiring_soon" | "expired";

interface DraftState extends FoodPayload {}

function emptyDraft(deviceId: number | undefined): DraftState {
  return {
    device: deviceId ?? null,
    name: "",
    category: "",
    quantity: 1,
    expiry_date: todayIso(7),
    storage_location: "Fridge",
  };
}

export function InventoryPage() {
  const { notify } = useToast();

  const loader = useCallback(async () => {
    const [items, devices] = await Promise.all([
      api.food.list({ ordering: "expiry_date" }),
      api.devices.list({ ordering: "name" }),
    ]);
    return { items, devices };
  }, []);

  const { data, error, loading, reload } = useAsync(loader);

  const [search, setSearch] = useState("");
  const [deviceFilter, setDeviceFilter] = useState<number | "">("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [locationFilter, setLocationFilter] = useState<"" | StorageLocation>("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("");
  const [ordering, setOrdering] = useState("expiry_date");

  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<FoodItem | null>(null);
  const [deleting, setDeleting] = useState<FoodItem | null>(null);
  const [draft, setDraft] = useState<DraftState>(() => emptyDraft(undefined));
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const items = useMemo(() => data?.items ?? [], [data]);
  const devices = useMemo(() => data?.devices ?? [], [data]);
  const categories = useMemo(() => {
    const found = new Set(items.map((item) => item.category).filter(Boolean));
    CATEGORY_SUGGESTIONS.forEach((category) => found.add(category));
    return [...found].sort((a, b) => a.localeCompare(b));
  }, [items]);

  const counts = useMemo(
    () => ({
      total: items.length,
      fresh: items.filter((item) => item.freshness_status === "fresh").length,
      expiring: items.filter((item) => item.freshness_status === "expiring_soon").length,
      expired: items.filter((item) => item.freshness_status === "expired").length,
    }),
    [items],
  );

  const visible = useMemo(() => {
    const term = search.trim().toLowerCase();
    const filtered = items.filter((item) => {
      if (
        term &&
        `${item.name} ${item.category} ${item.device_name ?? "account inventory"}`
          .toLowerCase()
          .indexOf(term) === -1
      ) {
        return false;
      }
      if (deviceFilter !== "" && item.device !== deviceFilter) return false;
      if (categoryFilter && item.category !== categoryFilter) return false;
      if (locationFilter && item.storage_location !== locationFilter) return false;
      if (statusFilter && item.freshness_status !== statusFilter) return false;
      return true;
    });

    const sorted = [...filtered];
    sorted.sort((a, b) => {
      switch (ordering) {
        case "-expiry_date":
          return b.expiry_date.localeCompare(a.expiry_date);
        case "name":
          return a.name.localeCompare(b.name);
        case "-name":
          return b.name.localeCompare(a.name);
        case "category":
          return a.category.localeCompare(b.category);
        case "-added_at":
          return b.added_at.localeCompare(a.added_at);
        case "expiry_date":
        default:
          return a.expiry_date.localeCompare(b.expiry_date);
      }
    });
    return sorted;
  }, [items, search, deviceFilter, categoryFilter, locationFilter, statusFilter, ordering]);

  function openCreate() {
    setDraft(emptyDraft(devices[0]?.id));
    setFormError(null);
    setCreating(true);
  }

  function openEdit(item: FoodItem) {
    setDraft({
      device: item.device,
      name: item.name,
      category: item.category === "Uncategorized" ? "" : item.category,
      quantity: item.quantity,
      expiry_date: item.expiry_date,
      storage_location: item.storage_location,
    });
    setFormError(null);
    setEditing(item);
  }

  function closeForm() {
    if (saving) return;
    setCreating(false);
    setEditing(null);
    setFormError(null);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setFormError(null);
    const payload: FoodPayload = {
      ...draft,
      name: draft.name.trim(),
      category: draft.category.trim() || "Uncategorized",
      quantity: Number(draft.quantity) || 1,
    };
    try {
      if (editing) {
        await api.food.update(editing.id, payload);
        notify(`${payload.name} was updated.`);
      } else {
        await api.food.create(payload);
        notify(`${payload.name} was added to your inventory.`);
      }
      closeForm();
      reload();
    } catch (caught) {
      setFormError(errorMessage(caught));
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!deleting) return;
    setSaving(true);
    try {
      await api.food.remove(deleting.id);
      notify(`${deleting.name} was removed.`);
      setDeleting(null);
      reload();
    } catch (caught) {
      notify(errorMessage(caught), "error");
    } finally {
      setSaving(false);
    }
  }

  function resetFilters() {
    setSearch("");
    setDeviceFilter("");
    setCategoryFilter("");
    setLocationFilter("");
    setStatusFilter("");
    setOrdering("expiry_date");
  }

  const filtersActive =
    search !== "" ||
    deviceFilter !== "" ||
    categoryFilter !== "" ||
    locationFilter !== "" ||
    statusFilter !== "" ||
    ordering !== "expiry_date";

  const formOpen = creating || editing !== null;

  return (
    <>
      <PageHeader
        title="Food inventory"
        subtitle="Track quantities, storage locations and expiry across your account and fridges."
        actions={
          <>
            <button type="button" className="btn btn-ghost" onClick={reload} disabled={loading}>
              <Icon name="refresh" size={17} />
              Refresh
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={openCreate}
            >
              <Icon name="plus" size={17} />
              Add food item
            </button>
          </>
        }
      />

      {!loading && devices.length === 0 && (
        <Notice tone="info" icon="box">
          You can add food to your account inventory now, without a fridge.{" "}
          <Link to="/devices" className="link-inline">
            Register a fridge <Icon name="arrowRight" size={14} />
          </Link>
        </Notice>
      )}

      <div className="stat-grid">
        <StatCard icon="box" label="Total items" value={counts.total} hint="Account and fridge inventory" />
        <StatCard icon="check" label="Fresh" value={counts.fresh} hint="More than 3 days left" tone="success" />
        <StatCard
          icon="clock"
          label="Expiring soon"
          value={counts.expiring}
          hint="Within the next 3 days"
          tone="warning"
        />
        <StatCard icon="alert" label="Expired" value={counts.expired} hint="Remove from storage" tone="danger" />
      </div>

      <Card
        title="Inventory"
        subtitle={
          filtersActive
            ? `${visible.length} of ${items.length} items match your filters`
            : `${items.length} item${items.length === 1 ? "" : "s"} tracked`
        }
        actions={
          filtersActive ? (
            <button type="button" className="btn btn-ghost btn-sm" onClick={resetFilters}>
              <Icon name="close" size={15} />
              Clear filters
            </button>
          ) : undefined
        }
      >
        <div className="filter-bar">
          <div className="search-box">
            <Icon name="search" size={16} />
            <input
              type="search"
              placeholder="Search food, category or location…"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              aria-label="Search inventory"
            />
          </div>

          <select
            value={deviceFilter}
            onChange={(event) =>
              setDeviceFilter(event.target.value === "" ? "" : Number(event.target.value))
            }
            aria-label="Filter by device"
          >
            <option value="">All inventory</option>
            {devices.map((device) => (
              <option key={device.id} value={device.id}>
                {device.name}
              </option>
            ))}
          </select>

          <select
            value={categoryFilter}
            onChange={(event) => setCategoryFilter(event.target.value)}
            aria-label="Filter by category"
          >
            <option value="">All categories</option>
            {categories.map((category) => (
              <option key={category} value={category}>
                {category}
              </option>
            ))}
          </select>

          <select
            value={locationFilter}
            onChange={(event) => setLocationFilter(event.target.value as "" | StorageLocation)}
            aria-label="Filter by storage location"
          >
            <option value="">Any storage</option>
            {STORAGE_LOCATIONS.map((location) => (
              <option key={location} value={location}>
                {location}
              </option>
            ))}
          </select>

          <select
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value as StatusFilter)}
            aria-label="Filter by freshness"
          >
            <option value="">Any freshness</option>
            <option value="fresh">Fresh</option>
            <option value="expiring_soon">Expiring soon</option>
            <option value="expired">Expired</option>
          </select>

          <select
            value={ordering}
            onChange={(event) => setOrdering(event.target.value)}
            aria-label="Sort inventory"
          >
            <option value="expiry_date">Expiry: soonest first</option>
            <option value="-expiry_date">Expiry: latest first</option>
            <option value="name">Name: A–Z</option>
            <option value="-name">Name: Z–A</option>
            <option value="category">Category</option>
            <option value="-added_at">Recently added</option>
          </select>
        </div>

        {error && <ErrorBanner message={error} onRetry={reload} />}

        {loading && !data ? (
          <div className="page-loading">
            <Spinner size={22} />
            <span>Loading inventory…</span>
          </div>
        ) : visible.length === 0 ? (
          <EmptyState
            icon="box"
            title={items.length ? "No items match your filters" : "Your inventory is empty"}
            description={
              items.length
                ? "Adjust the filters to see more food items."
                : "Add the first item so FreshGuard can track its expiry date and freshness."
            }
            action={
              items.length ? (
                <button type="button" className="btn btn-secondary btn-sm" onClick={resetFilters}>
                  Clear filters
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={openCreate}
                >
                  <Icon name="plus" size={16} />
                  Add food item
                </button>
              )
            }
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Food</th>
                  <th>Fridge / scope</th>
                  <th>Category</th>
                  <th className="align-right">Qty</th>
                  <th>Storage</th>
                  <th>Expiry</th>
                  <th>Freshness</th>
                  <th className="align-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <div className="cell-primary">
                        {item.image_url && (
                          <img
                            className="food-thumb"
                            src={item.image_url}
                            alt={`${item.name} photo`}
                          />
                        )}
                        <span className={`food-dot food-dot-${item.freshness_status}`} />
                        <strong>{item.name}</strong>
                      </div>
                    </td>
                    <td>
                      <span className="cell-sub">{item.device_name ?? "Account inventory"}</span>
                    </td>
                    <td>{item.category}</td>
                    <td className="align-right">{item.quantity}</td>
                    <td>
                      <Badge tone="info">{item.storage_location}</Badge>
                    </td>
                    <td>
                      <div className="cell-stack">
                        <span>{formatDate(item.expiry_date)}</span>
                        <small>{daysLabel(item.days_until_expiry)}</small>
                      </div>
                    </td>
                    <td>
                      <Badge tone={freshnessTone(item.freshness_status)}>
                        {freshnessLabel(item.freshness_status)}
                      </Badge>
                    </td>
                    <td>
                      <div className="row-actions">
                        <button
                          type="button"
                          className="icon-btn icon-btn-sm"
                          onClick={() => openEdit(item)}
                          aria-label={`Edit ${item.name}`}
                          title="Edit"
                        >
                          <Icon name="edit" size={15} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn icon-btn-sm icon-btn-danger"
                          onClick={() => setDeleting(item)}
                          aria-label={`Delete ${item.name}`}
                          title="Delete"
                        >
                          <Icon name="trash" size={15} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Modal
        open={formOpen}
        title={editing ? "Edit food item" : "Add food item"}
        description="Freshness is recalculated automatically from the expiry date."
        onClose={closeForm}
        footer={
          <>
            <button type="button" className="btn btn-ghost" onClick={closeForm} disabled={saving}>
              Cancel
            </button>
            <button type="submit" form="food-form" className="btn btn-primary" disabled={saving}>
              {saving ? <Spinner size={15} /> : <Icon name="check" size={16} />}
              {editing ? "Save changes" : "Add to inventory"}
            </button>
          </>
        }
      >
        {formError && <ErrorBanner message={formError} />}
        <form id="food-form" className="form-stack" onSubmit={handleSubmit}>
          <Field label="Food name" htmlFor="food-name">
            <input
              id="food-name"
              value={draft.name}
              onChange={(event) => setDraft((current) => ({ ...current, name: event.target.value }))}
              placeholder="Greek yoghurt"
              required
              maxLength={150}
              autoFocus
            />
          </Field>

          <div className="form-grid">
            <Field label="Fridge (optional)" htmlFor="food-device">
              <select
                id="food-device"
                value={draft.device ?? ""}
                onChange={(event) =>
                  setDraft((current) => ({
                    ...current,
                    device: event.target.value ? Number(event.target.value) : null,
                  }))
                }
              >
                <option value="">Account inventory (no fridge)</option>
                {devices.map((device) => (
                  <option key={device.id} value={device.id}>
                    {device.name} ({device.device_uid})
                  </option>
                ))}
              </select>
            </Field>

            <Field label="Category" htmlFor="food-category" hint="Optional; defaults to Uncategorized.">
              <input
                id="food-category"
                list="category-options"
                value={draft.category}
                onChange={(event) =>
                  setDraft((current) => ({ ...current, category: event.target.value }))
                }
                placeholder="Dairy"
                maxLength={100}
              />
              <datalist id="category-options">
                {CATEGORY_SUGGESTIONS.map((category) => (
                  <option key={category} value={category} />
                ))}
              </datalist>
            </Field>

            <Field label="Quantity" htmlFor="food-quantity">
              <input
                id="food-quantity"
                type="number"
                min={1}
                max={10000}
                value={draft.quantity}
                onChange={(event) =>
                  setDraft((current) => ({ ...current, quantity: Number(event.target.value) }))
                }
                required
              />
            </Field>

            <Field label="Expiry date" htmlFor="food-expiry">
              <input
                id="food-expiry"
                type="date"
                value={draft.expiry_date}
                onChange={(event) =>
                  setDraft((current) => ({ ...current, expiry_date: event.target.value }))
                }
                required
              />
            </Field>
          </div>

          <Field label="Storage location" htmlFor="food-location">
            <div className="segmented" role="group" aria-label="Storage location">
              {STORAGE_LOCATIONS.map((location) => (
                <button
                  key={location}
                  type="button"
                  className={draft.storage_location === location ? "is-active" : undefined}
                  onClick={() => setDraft((current) => ({ ...current, storage_location: location }))}
                >
                  {location}
                </button>
              ))}
            </div>
          </Field>
        </form>
      </Modal>

      <Modal
        open={deleting !== null}
        title="Remove this item?"
        description="The item is deleted permanently. Sensor history and other inventory are unaffected."
        size="sm"
        onClose={() => (saving ? undefined : setDeleting(null))}
        footer={
          <>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setDeleting(null)}
              disabled={saving}
            >
              Keep item
            </button>
            <button type="button" className="btn btn-danger" onClick={handleDelete} disabled={saving}>
              {saving ? <Spinner size={15} /> : <Icon name="trash" size={16} />}
              Remove item
            </button>
          </>
        }
      >
        <p>
          Remove <strong>{deleting?.name}</strong> from{" "}
          {deleting?.device_name ?? "your account inventory"}?
        </p>
      </Modal>
    </>
  );
}
