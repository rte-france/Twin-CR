/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

export interface SettingFieldDefinition {
  key: string;
  label: string;
  description: string;
  type: "boolean" | "string" | "number" | "string[]" | "select";
  options?: { label: string; value: string }[];
  defaultValue?: any;
  placeholder?: string;
}

/** A node of the settings tree. Fields are stored under the ids of their ancestors; `root` stores them at the top level. */
export interface SettingNode {
  id: string;
  title: string;
  description?: string;
  fields?: SettingFieldDefinition[];
  children?: SettingNode[];
  root?: boolean;
}

/** A node with fields, as shown in the panel. */
export interface SettingSection {
  id: string;
  title: string;
  description?: string;
  storage: string[];
  fields: SettingFieldDefinition[];
}
