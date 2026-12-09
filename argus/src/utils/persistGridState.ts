/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import type { ColumnState, GridApi, GridOptions, GridState, GridStateKey } from "ag-grid-community";

const STORAGE_PREFIX = "argus_grid_state:v2:";
// v1 saved the width of every column, so that none was auto-sized anymore
const OLD_STORAGE_PREFIX = "argus_grid_state:";
for (const key of Object.keys(localStorage)) {
  if (key.startsWith(OLD_STORAGE_PREFIX) && !key.startsWith(STORAGE_PREFIX)) localStorage.removeItem(key);
}
const MAX_KEY_LENGTH = 200;
const SAVE_DELAY_MS = 300;

// The parts setState can ignore
const ALL_KEYS: GridStateKey[] = [
  "aggregation", "columnGroup", "columnOrder", "columnPinning", "columnSizing", "columnVisibility", "filter",
  "focusedCell", "pagination", "rowPinning", "pivot", "cellSelection", "rowGroup", "rowGroupExpansion",
  "ssrmRowGroupExpansion", "rowSelection", "scroll", "sideBar", "sort",
];
// Bound to the rows of the moment (and possibly large), not to how the table is viewed
const NEVER_SAVED: (keyof GridState)[] = ["focusedCell", "rowSelection", "cellSelection", "rangeSelection"];
// Applied once there are rows: AG Grid applies them to the initial rows, here none yet (rows fetched after creation)
const ONCE_ROWS: GridStateKey[] = ["pagination", "scroll"];

export interface PersistGridStateOptions {
  /** Parts of the state not to save, e.g. "scroll" for a table that follows its last rows */
  exclude?: (keyof GridState)[];
}

// A short stable key, for the tables keyed by a long list of ids
function storageKey(key: string): string {
  if (key.length <= MAX_KEY_LENGTH) return STORAGE_PREFIX + key;
  let hash = 0;
  for (let i = 0; i < key.length; i++) hash = (Math.imul(31, hash) + key.charCodeAt(i)) | 0;
  return `${STORAGE_PREFIX}${key.slice(0, MAX_KEY_LENGTH)}#${(hash >>> 0).toString(36)}`;
}

function without(state: GridState, keys: Iterable<keyof GridState>): GridState {
  const result = { ...state };
  for (const key of keys) delete result[key];
  return result;
}

/** Apply only these parts of a state (setState resets the parts it is given no value for, unless ignored) */
function applyParts(api: GridApi, state: GridState, keys: GridStateKey[]) {
  api.setState(state, ALL_KEYS.filter((key) => !keys.includes(key)));
}

// The saved size, visibility and sort of columns added after the grid creation (their filters are set apart) (e.g. the live value columns, once the
// mapping is loaded), which AG Grid applies to the initial columns only
function savedColumnState(state: GridState, colIds: string[]): ColumnState[] {
  const sizes = new Map(state.columnSizing?.columnSizingModel.map((size) => [size.colId, size]));
  const hidden = new Set(state.columnVisibility?.hiddenColIds);
  const sortModel = state.sort?.sortModel ?? [];
  return colIds.map((colId) => {
    const size = sizes.get(colId);
    const sortIndex = sortModel.findIndex((sort) => sort.colId === colId);
    return {
      colId,
      ...(size ? { width: size.width, flex: size.flex ?? null } : {}),
      ...(state.columnVisibility ? { hide: hidden.has(colId) } : {}),
      ...(sortIndex >= 0 ? { sort: sortModel[sortIndex].sort, sortIndex } : {}),
    };
  });
}

/** The saved state of a grid, if any (e.g. to know whether its columns were sized by the user) */
export function savedGridState(key: string): GridState | undefined {
  try {
    const raw = localStorage.getItem(storageKey(key));
    return raw ? (JSON.parse(raw) as GridState) : undefined;
  } catch {
    return undefined;
  }
}

/**
 * Keep the state of a grid (filters, sort, page, scroll, column sizes/order/visibility) across its re-creations: when
 * its tab is shown again (dockview removes the content of a hidden tab), or Argus is restarted. Wraps the options
 * given to createGrid; key identifies the grid (e.g. a table type and its element ids).
 */
export function persistGridState<T>(key: string, options: GridOptions<T>, persistOptions: PersistGridStateOptions = {}): GridOptions<T> {
  const fullKey = storageKey(key);
  const excluded = new Set<keyof GridState>([...NEVER_SAVED, ...(persistOptions.exclude ?? [])]);
  const saved = savedGridState(key);
  const restored = saved ? without(saved, excluded) : undefined;
  let rowPartsPending = !!restored && ONCE_ROWS.some((part) => restored[part]);
  let timer: ReturnType<typeof setTimeout> | undefined;
  // Only the widths set by the user (dragging a column edge) are kept: the others are left to the grid (e.g. auto-sized)
  const userSizes = new Map((restored?.columnSizing?.columnSizingModel ?? []).map((size) => [size.colId, size]));
  let knownColumns = new Set<string>();

  const save = (state: GridState) => {
    const toSave = without(state, excluded);
    if (userSizes.size > 0) toSave.columnSizing = { columnSizingModel: [...userSizes.values()] };
    else delete toSave.columnSizing;
    // Not the page and scroll of the empty grid, before the restore
    if (rowPartsPending && restored) {
      for (const part of ONCE_ROWS) (toSave as Record<string, unknown>)[part] = restored[part];
    }
    try {
      localStorage.setItem(fullKey, JSON.stringify(toSave));
    } catch (e) {
      console.warn(`Cannot save the state of grid ${key}`, e);
    }
  };

  return {
    ...options,
    initialState: restored ? without(restored, ONCE_ROWS) : options.initialState,
    onColumnResized: (event) => {
      options.onColumnResized?.(event);
      if (event.finished && event.source === "uiColumnResized") {
        for (const column of event.columns ?? []) {
          const flex = column.getFlex();
          userSizes.set(column.getColId(), { colId: column.getColId(), width: column.getActualWidth(), ...(flex ? { flex } : {}) });
        }
      }
    },
    onStateUpdated: (event) => {
      options.onStateUpdated?.(event);
      clearTimeout(timer);
      const state = event.state;
      timer = setTimeout(() => save(state), SAVE_DELAY_MS);
    },
    onGridPreDestroyed: (event) => {
      options.onGridPreDestroyed?.(event);
      clearTimeout(timer);
      save(event.api.getState());
    },
    onModelUpdated: (event) => {
      options.onModelUpdated?.(event);
      if (rowPartsPending && restored && event.api.getDisplayedRowCount() > 0) {
        rowPartsPending = false;
        applyParts(event.api, restored, ONCE_ROWS);
      }
    },
    onNewColumnsLoaded: (event) => {
      options.onNewColumnsLoaded?.(event);
      const columns = (event.api.getColumns() ?? []).map((column) => column.getColId());
      const added = columns.filter((colId) => !knownColumns.has(colId));
      knownColumns = new Set(columns);
      if (restored && event.source !== "gridInitializing" && added.length > 0) {
        event.api.applyColumnState({ state: savedColumnState(restored, added) });
        // Their filters too (e.g. a network table, created before its schema is loaded, so without columns)
        const savedFilters = restored.filter?.filterModel ?? {};
        const addedFilters = Object.fromEntries(added.filter((colId) => colId in savedFilters).map((colId) => [colId, savedFilters[colId]]));
        if (Object.keys(addedFilters).length > 0) event.api.setFilterModel({ ...event.api.getFilterModel(), ...addedFilters });
      }
    },
  };
}
