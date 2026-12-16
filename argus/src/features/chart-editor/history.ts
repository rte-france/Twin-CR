/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { GmSseData } from "@/services/game-master/service";

/**
 * Concatenates `points`, dropping those before `minTime` except the latest one of each id, moved to `minTime`: a value
 * published on change stays drawn from there. The moved points come first, so that a real point at `minTime` wins
 * (the chart keeps the last value of a time).
 */
export const pruneHistory = (points: GmSseData[][], minTime: number): GmSseData[] => {
  const kept: GmSseData[] = [];
  const before = new Map<string, GmSseData>();
  for (const list of points) {
    for (const e of list) {
      if (e.time >= minTime) {
        kept.push(e);
      } else if (e.time >= (before.get(e.id)?.time ?? -Infinity)) {
        before.set(e.id, e);
      }
    }
  }
  const moved = [...before.values()].map((e) => ({ ...e, time: minTime }));
  return [...moved, ...kept];
};
