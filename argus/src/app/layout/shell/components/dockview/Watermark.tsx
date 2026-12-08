/*
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { IWatermarkPanelProps } from "dockview";
import twincrLogo from "@/assets/twincr-logo.svg";

export const Watermark = (_props: IWatermarkPanelProps) => {
  return (
    <div
      class="relative flex flex-col items-center justify-center h-full w-full overflow-hidden select-none"
      style={{
        "background-color": "var(--bg)",
        "background-image":
          "radial-gradient(color-mix(in srgb, var(--sidebar-active), transparent 88%) 1.5px, var(--bg) 1.5px)",
        "background-size": "30px 30px",
      }}
    >
      <div
        class="absolute inset-0"
        style={{
          background: "radial-gradient(circle, transparent 10%, var(--bg) 85%)",
        }}
      />

      <div class="relative z-10 flex flex-col items-center p-6 text-center">
        <div class="mb-12 group relative">
          <div
            class="absolute inset-0 blur-3xl rounded-full scale-150 group-hover:opacity-40 transition-opacity duration-1000"
            style={{
              background: "var(--title-color)",
              opacity: "0.12",
            }}
          />

          <div
            class="relative w-64 aspect-[101.3/21] transition-all duration-700 ease-in-out group-hover:scale-105"
            style={{
              "background-color": "var(--title-color)",
              "mask-image": `url(${twincrLogo})`,
              "-webkit-mask-image": `url(${twincrLogo})`,
              "mask-size": "contain",
              "-webkit-mask-size": "contain",
              "mask-repeat": "no-repeat",
              "-webkit-mask-repeat": "no-repeat",
              filter:
                "drop-shadow(0 4px 20px color-mix(in srgb, var(--title-color), transparent 80%))",
            }}
          />
        </div>

        <div class="max-w-md space-y-6">
          <div class="space-y-1">
            <h2
              class="text-4xl font-bold tracking-tighter uppercase italic"
              style={{
                color: "var(--title-color)",
                "font-family": "var(--title-font)",
              }}
            >
              French Pilot
            </h2>
          </div>

          <div
            class="h-px w-32 mx-auto"
            style={{
              background:
                "linear-gradient(90deg, transparent, var(--border), transparent)",
            }}
          />

          <p
            class="text-lg leading-relaxed"
            style={{
              color: "var(--fg)",
              "font-family": "var(--font)",
            }}
          >
            Your workspace is empty.
          </p>
          <p class="text-sm opacity-60">Add equipment to begin monitoring.</p>
        </div>
      </div>
    </div>
  );
};
