/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { Effect } from "effect";
import { createSignal } from "solid-js";
import { getDefaultSettings } from "@/utils/getDefaultSettings";
import { getSettingsCommand, patchSettingsCommand } from "./api";
import type { SettingsType } from "./schemas";

const isObject = (value: unknown): value is Record<string, any> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** Stored values win; defaults fill the missing keys, at any depth. */
const mergeDefaults = (
  defaults: Record<string, any>,
  stored: Record<string, any>,
): Record<string, any> => {
  const merged = { ...defaults };
  for (const [key, value] of Object.entries(stored)) {
    merged[key] =
      isObject(value) && isObject(defaults[key])
        ? mergeDefaults(defaults[key], value)
        : value;
  }
  return merged;
};

export const withDefaults = (stored: Record<string, any>): SettingsType =>
  mergeDefaults(getDefaultSettings(), stored);

// shortcut: SettingsType is a Record<string, any>, sections are not typed; type them once the sections are stable
const [state, setState] = createSignal<SettingsType>(getDefaultSettings());

/** Synchronous, reactive view of the settings (Tauri is the source, defaults fill the gaps). */
export const getSettings = (): SettingsType => state();

export const applySettings = (stored: SettingsType) => setState(withDefaults(stored));

/** Called before the first render, so synchronous reads see the stored values. */
export const loadSettingsAtBoot = () =>
  Effect.runPromise(
    getSettingsCommand().pipe(
      Effect.tap(applySettings),
      Effect.catchAll((err) =>
        Effect.logError("Failed to load settings, using defaults", err),
      ),
    ),
  );

/** Persists a patch outside the Effect runtime (for callers that cannot await a layer). */
export const patchSettingsNow = (patch: Record<string, any>) =>
  Effect.runPromise(
    patchSettingsCommand({ patch }).pipe(Effect.tap(applySettings)),
  );
