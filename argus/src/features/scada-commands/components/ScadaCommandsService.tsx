/*
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { createLogService } from "@/utils/createLogService";

export interface ScadaCommandEvent {
  command: string;
  command_source: string;
  time?: number;
}

export const ScadaCommandsService = createLogService<ScadaCommandEvent>({
  historyEndpoint: "/history-scada-commands",
  sseEndpoint: "/sub-scada-commands",
  normalizeEvent: (event) => {
    if (typeof event !== "object" || event === null || Array.isArray(event)) {
      return null;
    }

    const data = event as Record<string, unknown>;
    return {
      // History rows already contain a serialized command. Live SSE messages
      // contain the raw control payload, which must be serialized for display.
      command:
        typeof data.command === "string" ? data.command : JSON.stringify(data),
      command_source:
        typeof data.command_source === "string" ? data.command_source : "",
      time:
        typeof data.time === "number" &&
        Number.isFinite(data.time) &&
        data.time >= 0
          ? data.time
          : undefined,
    };
  },
  getKey: (e) => `${e.time}-${e.command_source}-${e.command}`,
});
