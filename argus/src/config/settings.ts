/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import type { SettingNode, SettingSection } from "@/types/settings.type";

export const SETTINGS: SettingNode[] = [
  {
    id: "application",
    title: "Application",
    description: "Runtime environment and services of Argus",
    fields: [
      {
        key: "environment",
        label: "Environment",
        description:
          "Development enables the local dev entries (local compose sign-in, local lobby)",
        type: "select",
        options: [
          { label: "Development", value: "development" },
          { label: "Staging", value: "staging" },
          { label: "Production", value: "production" },
        ],
        defaultValue: "production",
      },
    ],
    children: [
      {
        id: "oauth",
        title: "Oauth",
        description: "Keycloak server for authentification",
        fields: [
          {
            key: "keycloak_url",
            label: "Keycloak Url",
            description: "Url of Keycloak server",
            type: "string",
            defaultValue: "https://twincr.localhost/keycloak",
          },
          {
            key: "keycloak_dev_url",
            label: "Keycloak Dev Url",
            description:
              "Keycloak of a local compose stack, offered at sign-in in development",
            type: "string",
            defaultValue: "https://localhost:8443",
          },
          {
            key: "keycloak_realm",
            label: "Keycloak Realm",
            description: "Realm of Keycloak",
            type: "string",
            defaultValue: "twincr",
          },
          {
            key: "keycloak_client_id",
            label: "Keycloak Client",
            description: "Client of Keycloak",
            type: "string",
            defaultValue: "session-manager-client",
          },
          {
            key: "oauth_dev_port",
            label: "OAuth Dev Port",
            description:
              "Port used for local OAuth redirect server in development",
            type: "number",
            defaultValue: 8005,
          },
        ],
      },
      {
        id: "lobby",
        title: "Lobby",
        description: "Session manager used by the lobby",
        fields: [
          {
            key: "session_manager_url",
            label: "Session Manager Url",
            description: "Url of the session manager API",
            type: "string",
            defaultValue: "http://localhost:8090",
          },
        ],
      },
    ],
  },
  {
    id: "network",
    title: "Network",
    children: [
      {
        id: "proxy",
        title: "Proxy",
        description:
          "Configure proxy rules and network routing for Argus background workers.",
        // Rust reads proxy and no_proxy at the top level of settings.json
        root: true,
        fields: [
          {
            key: "proxy",
            label: "HTTP / HTTPS Proxy",
            description:
              "Proxy server URL used by HttpManager (e.g. http://127.0.0.1:8080).",
            type: "string",
            placeholder: "http://127.0.0.1",
          },
          {
            key: "no_proxy",
            label: "No Proxy Hosts",
            description:
              "Comma-separated list of hostnames or IPs bypassing the proxy.",
            type: "string[]",
            placeholder: "http://127.0.0.1",
          },
        ],
      },
    ],
  },
];

const flatten = (
  nodes: SettingNode[],
  parents: SettingNode[] = [],
): SettingSection[] =>
  nodes.flatMap((node) => {
    const chain = [...parents, node];
    const own: SettingSection[] = node.fields?.length
      ? [
          {
            id: chain.map((n) => n.id).join("."),
            title: chain.map((n) => n.title).join(" › "),
            description: node.description,
            storage: chain.reduce<string[]>(
              (path, n) => (n.root ? [] : [...path, n.id]),
              [],
            ),
            fields: node.fields,
          },
        ]
      : [];
    return [...own, ...flatten(node.children ?? [], chain)];
  });

/** The panel's sections, one per node that has fields, in tree order. */
export const SETTING_SECTIONS = flatten(SETTINGS);
