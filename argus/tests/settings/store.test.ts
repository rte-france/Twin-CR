/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { describe, it, expect } from "vitest";
import { withDefaults } from "@/services/settings/store";

describe("withDefaults", () => {
  it("keeps stored values and fills the missing keys at any depth", () => {
    const s = withDefaults({ application: { oauth: { keycloak_realm: "custom" } } });

    expect(s.application.oauth.keycloak_realm).toBe("custom");
    expect(s.application.oauth.keycloak_client_id).toBe("session-manager-client");
    expect(s.application.lobby.session_manager_url).toBe("http://localhost:8090");
  });

  it("fills every default when nothing is stored yet", () => {
    const s = withDefaults({});

    expect(s.application.environment).toBe("production");
    expect(s.proxy).toBeNull();
  });
});
