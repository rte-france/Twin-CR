# Tauri + Solid + Typescript

This template should help get you started developing with Tauri, Solid and Typescript in Vite.

## Recommended IDE Setup

- [VS Code](https://code.visualstudio.com/) + [Tauri](https://marketplace.visualstudio.com/items?itemName=tauri-apps.tauri-vscode) + [rust-analyzer](https://marketplace.visualstudio.com/items?itemName=rust-lang.rust-analyzer)

## Setup variables

Argus settings live in Tauri's `settings.json` (app config directory), which is the single source of truth.
Edit them in the Settings panel; defaults are declared in `src/config/settings.ts`. Missing keys fall back to these defaults.

The settings tree is `application` (`environment`, `oauth`, `lobby`) and `network` (`proxy`).
The `application.environment` setting (`development`, `staging`, `production`) enables the local dev entries.

Argus needs Keycloak served over HTTPS. Follow the setup in
[keycloak/README.md](../keycloak/README.md) first — generating the certificate,
trusting it, and mapping the `keycloak` hostname.

`application.lobby.session_manager_url` (Settings > Application > Lobby) does differ by mode: `http://localhost:8090` natively,
`http://session-manager:8090` inside docker compose (profile `argus`).

The HERGE GIS viewer reads the URL of its ArcGIS REST services from the settings
saved by its configuration panel. When none is saved yet, it uses the `HERGE_URL`
environment variable, then `http://localhost:6080/arcgis/rest/services/HERGE`.
