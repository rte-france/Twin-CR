/*
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { render } from "solid-js/web";
import { App } from "./app";

import { bootstrapFetchBridge } from "@/utils/bootstrapFetchBridge";
import { bootstrapFileSystemBridge } from "@/utils/bootstrapFileSystemBridge";
import { loadSettingsAtBoot } from "@/services/settings";

import "./icons-bundle";
import "./styles/index.css";

bootstrapFetchBridge();
bootstrapFileSystemBridge();

loadSettingsAtBoot().then(() =>
  render(() => <App />, document.getElementById("root") as HTMLElement),
);
