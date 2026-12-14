/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { getSettings } from "@/services/settings";

/** Configured Keycloak, used to start a login. */
export const getKeycloak = () => {
  const kc = getSettings().application.oauth;
  return {
    url: kc.keycloak_url as string,
    realm: kc.keycloak_realm as string,
    clientId: kc.keycloak_client_id as string,
    oauthDevPort: Number(kc.oauth_dev_port),
  };
};

/** Realm URL of the session: the token issuer when known, else the configured Keycloak. */
export const getRealmUrl = (issuer?: string | null) => {
  if (issuer) return issuer;
  const kc = getKeycloak();
  return `${kc.url}/realms/${kc.realm}`;
};
