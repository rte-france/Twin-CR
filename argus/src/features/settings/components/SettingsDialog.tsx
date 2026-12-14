/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { Dialog } from "@kobalte/core/dialog";
import { FiX } from "solid-icons/fi";

/** Hosts the `<argus-settings>` MFE (registered by features/settings) in a modal. */
export const SettingsDialog = (props: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) => (
  <Dialog open={props.open} onOpenChange={props.onOpenChange}>
    <Dialog.Portal>
      <Dialog.Overlay class="fixed inset-0 z-50 bg-black/40 backdrop-blur-[2px]" />
      <div class="fixed inset-0 z-50 flex items-center justify-center p-6 pointer-events-none">
        <Dialog.Content class="pointer-events-auto flex flex-col w-full max-w-5xl h-[80vh] rounded-lg bg-[var(--bg)] text-[var(--fg)] border border-[var(--border)] shadow-xl overflow-hidden outline-none">
          <div class="h-10 px-4 flex items-center justify-between shrink-0 border-b border-[var(--border)] bg-[var(--sidebar-bg)]">
            <Dialog.Title class="text-sm font-medium text-[var(--title-color)]">
              Settings
            </Dialog.Title>
            <Dialog.CloseButton class="text-[var(--icons)] hover:text-[var(--icons-hover)] transition-colors rounded p-1 hover:bg-[var(--theme-hover)]">
              <FiX class="w-4 h-4" />
            </Dialog.CloseButton>
          </div>
          <argus-settings class="flex-1 min-h-0 block" />
        </Dialog.Content>
      </div>
    </Dialog.Portal>
  </Dialog>
);
