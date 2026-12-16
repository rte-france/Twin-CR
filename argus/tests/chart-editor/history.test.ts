/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { describe, expect, it } from "vitest";
import { pruneHistory } from "@/features/chart-editor/history";

describe("pruneHistory", () => {
  it("keeps the latest point before minTime per id, moved to minTime and placed first", () => {
    const pruned = pruneHistory(
      [
        [{ id: "ts", value: 2, time: 5 }, { id: "tm", value: 1, time: 12 }],
        [{ id: "ts", value: 1, time: 3 }, { id: "tm", value: 0, time: 8 }, { id: "tm", value: 3, time: 10 }],
      ],
      10,
    );
    expect(pruned).toEqual([
      { id: "ts", value: 2, time: 10 },
      { id: "tm", value: 0, time: 10 },
      { id: "tm", value: 1, time: 12 },
      { id: "tm", value: 3, time: 10 },
    ]);
  });
});
