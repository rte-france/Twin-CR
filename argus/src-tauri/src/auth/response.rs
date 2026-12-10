/*
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

pub const HTML_RESPONSE: &str = r#"<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Argus Authentication</title>
  <style>
    * {
      box-sizing: border-box;
    }
    body {
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      background-color: #111215;
      background-image:
        radial-gradient(circle at 50% 45%, rgba(26, 29, 36, 0.45) 0%, #111215 72%),
        url("data:image/svg+xml,%3Csvg width='84' height='48' viewBox='0 0 84 48' xmlns='http://www.w3.org/2000/svg'%3E%3Cpath d='M0 0h12v6H0V0zm28 8h12v6H28V8zm14-8h12v6H42V0zm14 0h12v6H56V0zm0 8h12v6H56V8zM42 8h12v6H42V8zm0 16h12v6H42v-6zm14-8h12v6H56v-6zm14 0h12v6H70v-6zm0-16h12v6H70V0zM28 32h12v6H28v-6zM14 16h12v6H14v-6zM0 24h12v6H0v-6zm0 8h12v6H0v-6zm14 0h12v6H14v-6zm14 8h12v6H28v-6zm-14 0h12v6H14v-6zm28 0h12v6H42v-6zm14-8h12v6H56v-6zm0-8h12v6H56v-6zm14 8h12v6H70v-6zm0 8h12v6H70v-6zM14 24h12v6H14v-6zm14-8h12v6H28v-6zM14 8h12v6H14V8zM0 8h12v6H0V8z' fill='%23ffffff' fill-opacity='0.032' fill-rule='evenodd'/%3E%3C/svg%3E");
      color: #f4f4f5;
      position: relative;
      overflow: hidden;
      -webkit-font-smoothing: antialiased;
    }

    .outer-rails {
      position: fixed;
      top: 0;
      bottom: 0;
      left: 36px;
      right: 36px;
      border-left: 1px solid rgba(255, 255, 255, 0.05);
      border-right: 1px solid rgba(255, 255, 255, 0.05);
      pointer-events: none;
    }

    .grid-frame {
      position: fixed;
      top: 56px;
      bottom: 56px;
      left: 36px;
      right: 36px;
      border-top: 1px solid rgba(255, 255, 255, 0.06);
      border-bottom: 1px solid rgba(255, 255, 255, 0.06);
      pointer-events: none;
    }

    .inner-columns {
      position: fixed;
      top: 0;
      bottom: 0;
      left: 50%;
      transform: translateX(-50%);
      width: min(1040px, calc(100vw - 72px));
      border-left: 1px dashed rgba(255, 255, 255, 0.07);
      border-right: 1px dashed rgba(255, 255, 255, 0.07);
      pointer-events: none;
    }

    .crosshair {
      position: absolute;
      width: 9px;
      height: 9px;
    }
    .crosshair::before,
    .crosshair::after {
      content: "";
      position: absolute;
      background: rgba(255, 255, 255, 0.28);
    }
    .crosshair::before { top: 4px; left: 0; width: 9px; height: 1px; }
    .crosshair::after { left: 4px; top: 0; width: 1px; height: 9px; }

    .ch-tl { top: 52px; left: -5px; }
    .ch-tr { top: 52px; right: -5px; }
    .ch-bl { bottom: 52px; left: -5px; }
    .ch-br { bottom: 52px; right: -5px; }

    .content {
      text-align: center;
      padding: 24px;
      z-index: 1;
      animation: fadeUp 0.55s cubic-bezier(0.16, 1, 0.3, 1) forwards;
    }
    h1 {
      font-family: "Instrument Serif", "Newsreader", Georgia, "Times New Roman", serif;
      font-style: italic;
      font-weight: 400;
      font-size: 30px;
      letter-spacing: 0.01em;
      color: #f4f4f5;
      margin: 0 0 14px;
    }
    p {
      font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace;
      font-size: 13px;
      line-height: 1.6;
      color: #8b909a;
      margin: 0;
    }
    p span {
      color: #cbd5e1;
    }

    @keyframes fadeUp {
      from {
        opacity: 0;
        transform: translateY(6px);
      }
      to {
        opacity: 1;
        transform: translateY(0);
      }
    }
  </style>
</head>
<body>
  <div class="outer-rails"></div>
  <div class="grid-frame"></div>
  <div class="inner-columns">
    <div class="crosshair ch-tl"></div>
    <div class="crosshair ch-tr"></div>
    <div class="crosshair ch-bl"></div>
    <div class="crosshair ch-br"></div>
  </div>

  <div class="content">
    <h1>Authentication Successful</h1>
    <p>You have successfully signed into <span>Argus</span> and can close this tab at any time.</p>
  </div>
</body>
</html>"#;
