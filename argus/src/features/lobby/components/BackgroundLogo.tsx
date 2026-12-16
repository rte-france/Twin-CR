/*
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import twincrLogo from "@/assets/twincr-logo.svg";

export function BackgroundLogo() {
  return (
    <div class="absolute inset-0 z-0 flex items-center justify-center pointer-events-none">
      <div class="opacity-30 scale-125">
        <div class="relative group">
          <div
            class="absolute inset-x-0 -inset-y-4 blur-3xl opacity-20 scale-150"
            style={{ background: "var(--title-color)" }}
          />

          <div class="relative w-72">
            <div
              class="w-full aspect-[101.3/21]"
              style={{
                "background-color": "var(--title-color)",
                "mask-image": `url(${twincrLogo})`,
                "-webkit-mask-image": `url(${twincrLogo})`,
                "mask-size": "contain",
                "-webkit-mask-size": "contain",
                "mask-repeat": "no-repeat",
                "-webkit-mask-repeat": "no-repeat",
              }}
            />
            <div class="text-center">
              <h2
                class="text-3xl font-bold tracking-tighter uppercase italic opacity-90"
                style={{
                  color: "var(--title-color)",
                  "font-family": "var(--title-font)",
                }}
              >
                French Pilot
              </h2>
              <p class="text-[10px] font-mono uppercase tracking-[0.4em] opacity-80 italic">
                Central Control Terminal
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
