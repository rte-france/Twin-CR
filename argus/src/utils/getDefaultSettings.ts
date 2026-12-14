/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { SETTING_SECTIONS } from "@/config/settings";

export const getDefaultSettings = (): Record<string, any> => {
  const defaults: Record<string, any> = {};

  for (const section of SETTING_SECTIONS) {
    let target = defaults;
    for (const key of section.storage) {
      if (!target[key]) target[key] = {};
      target = target[key];
    }
    for (const field of section.fields) {
      target[field.key] = field.defaultValue ?? null;
    }
  }

  return defaults;
};
