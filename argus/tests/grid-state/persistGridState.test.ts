/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { describe, expect, it } from "vitest";
import type { GridApi, GridState } from "ag-grid-community";
import { persistGridState, savedGridState } from "@/utils/persistGridState";

describe("persistGridState", () => {
  it("saves the state of a grid when it is destroyed, and restores it at the next creation", () => {
    const state: GridState = {
      sort: { sortModel: [{ colId: "id", sort: "desc" }] },
      pagination: { page: 2, pageSize: 50 },
      rowSelection: ["GEN_1"],
    };
    const first = persistGridState("test-grid", {});
    first.onGridPreDestroyed!({ api: { getState: () => state } as unknown as GridApi } as any);

    expect(savedGridState("test-grid")).toEqual({ sort: state.sort, pagination: state.pagination });  // Not the selection
    // The page once there are rows
    expect(persistGridState("test-grid", {}).initialState).toEqual({ sort: state.sort });
  });
});
