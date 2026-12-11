/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { SETTINGS } from "@/config/settings";

export const getDefaultSettings = (): Record<string, any> => {
  const defaults: Record<string, any> = {};

  for (const section of SETTINGS) {
    if (section.id === "network") {
      // Root fields for network (proxy, no_proxy) required by Rust Settings struct
      for (const field of section.fields) {
        defaults[field.key] = field.defaultValue ?? null;
      }
    } else {
      const sectionObj: Record<string, any> = {};
      for (const field of section.fields) {
        sectionObj[field.key] = field.defaultValue ?? null;
      }
      defaults[section.id] = sectionObj;
    }
  }

  return defaults;
};
