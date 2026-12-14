/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { createSignal, Show, type JSX } from "solid-js";
import { useNavigate } from "@solidjs/router";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { FiArrowLeft, FiSettings, FiX } from "solid-icons/fi";
import { SettingsDialog } from "@/features/settings/components/SettingsDialog";

/** Window frame shared by the pre-session screens (sign-in, local lobby). */
export function LobbyLayout(props: {
  title: string;
  showBack?: boolean;
  children: JSX.Element;
}) {
  const appWindow = getCurrentWindow();
  const navigate = useNavigate();
  const [settingsOpen, setSettingsOpen] = createSignal(false);

  return (
    <div class="flex flex-col h-screen overflow-hidden select-none font-sans">
      <div
        data-tauri-drag-region
        class="h-10 shrink-0 flex items-center justify-between px-4 bg-[var(--sidebar-bg)] border-b border-[var(--border-light)] z-50"
      >
        <div class="flex items-center gap-2">
          <Show when={props.showBack}>
            <button
              onClick={() => navigate(-1)}
              title="Back"
              class="w-7 h-7 flex items-center justify-center rounded-md hover:bg-[var(--theme-hover)] transition-all"
            >
              <FiArrowLeft class="w-4 h-4" />
            </button>
          </Show>
          <h1 class="text-sm font-medium">{props.title}</h1>
        </div>
        <div class="flex items-center gap-1">
          <button
            onClick={() => setSettingsOpen(true)}
            title="Settings"
            class="w-7 h-7 flex items-center justify-center rounded-md hover:bg-[var(--theme-hover)] transition-all"
          >
            <FiSettings class="w-4 h-4" />
          </button>
          <button
            onClick={() => appWindow.close()}
            class="w-7 h-7 flex items-center justify-center rounded-md hover:bg-red-500/20 hover:text-red-500 transition-all group"
        >
            <FiX class="w-4 h-4 group-active:scale-95" />
          </button>
        </div>
      </div>

      <div class="relative flex-1 min-h-0 flex flex-col bg-[var(--bg)] text-[var(--fg)]">
        {props.children}
      </div>

      <SettingsDialog open={settingsOpen()} onOpenChange={setSettingsOpen} />
    </div>
  );
}
