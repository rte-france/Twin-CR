/*
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { createMemo } from "solid-js";
import { openUrl } from "@tauri-apps/plugin-opener";
import { tokenParsed, setAccessToken, setRefreshToken } from "../stores/authStore";
import { getKeycloak, getRealmUrl } from "../keycloak-settings";

export const useAuth = () => {
  const getClientId = () => getKeycloak().clientId;

  const user = () => {
    const parsed = tokenParsed();
    return {
      username: parsed?.preferred_username || parsed?.name || "User",
      email: parsed?.email || "",
      initial: (parsed?.preferred_username || parsed?.name || "U")
        .charAt(0)
        .toUpperCase(),
    };
  };

  const hasRole = (role: string) => {
    const parsed = tokenParsed();
    return parsed?.resource_access?.[getClientId()]?.roles?.includes(role) ?? false;
  };

  const isTemplateManager = createMemo(() => hasRole("template_manager"));
  const isSessionLauncher = createMemo(() => hasRole("session_launcher"));
  const isParticipantGM = createMemo(() => hasRole("participant_gm"));
  const isParticipantOP = createMemo(() => hasRole("participant_operator"));

  const isAuthenticated = createMemo(() => {
    const parsed = tokenParsed();
    return !!parsed?.sub;
  });

  const logout = async () => {
    const realmUrl = getRealmUrl(tokenParsed()?.iss);
    const kc = getKeycloak();
    setAccessToken(null);
    setRefreshToken(null);
    sessionStorage.removeItem("oauth_verifier");
    sessionStorage.removeItem("oauth_state");
    sessionStorage.removeItem("oauth_redirect_uri");

    const logoutUrl = `${realmUrl}/protocol/openid-connect/logout?client_id=${kc.clientId}`;
    await openUrl(logoutUrl);
  };

  const manageAccount = async () => {
    const accountUrl = `${getRealmUrl(tokenParsed()?.iss)}/account/`;
    await openUrl(accountUrl);
  };

  return {
    user,
    tokenParsed: () => tokenParsed(),
    isAuthenticated,
    roles: () => {
      const parsed = tokenParsed();
      return parsed?.resource_access?.[getClientId()]?.roles || [];
    },
    hasRole,
    logout,
    manageAccount,
    isTemplateManager,
    isSessionLauncher,
    isParticipantGM,
    isParticipantOP,
    username: () => user().username,
  };
};
