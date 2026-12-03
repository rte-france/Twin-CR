/*
Copyright (c) 2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { Dialog } from "@kobalte/core/dialog";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { FiX } from "solid-icons/fi";
import { createSignal } from "solid-js";

export const CloseDialog = () => {
  const [open, setOpen] = createSignal(false);
  const appWindow = getCurrentWindow();

  const handleConfirmClose = () => {
    setOpen(false);
    void appWindow.close();
  };

  return (
    <Dialog open={open()} onOpenChange={setOpen}>
      <Dialog.Trigger
        aria-label="Close application"
        class="w-7 h-7 flex items-center justify-center rounded-md text-icons hover:bg-toast-border-error/20 hover:text-toast-border-error transition-all group cursor-pointer outline-none"
      >
        <FiX class="w-4 h-4 group-active:scale-95" />
      </Dialog.Trigger>

      <Dialog.Portal>
        <Dialog.Overlay class="fixed inset-0 z-50 bg-black/40 backdrop-blur-[2px] animate-in fade-in duration-150" />
        <div class="fixed inset-0 z-50 flex items-center justify-center p-4 pointer-events-none">
          <Dialog.Content class="pointer-events-auto w-full max-w-sm rounded-lg bg-popover-bg text-fg border border-popover-border shadow-[var(--popover-shadow)] p-5 outline-none animate-in fade-in zoom-in-95 duration-150 font-sans">
            <div class="flex items-center justify-between pb-3 border-b border-border">
              <Dialog.Title class="text-sm font-semibold text-title-color">
                Exit Argus
              </Dialog.Title>
              <Dialog.CloseButton class="text-icons hover:text-icons-hover hover:bg-[var(--theme-hover)] rounded p-1 transition-colors cursor-pointer outline-none">
                <FiX class="w-4 h-4" />
              </Dialog.CloseButton>
            </div>

            <Dialog.Description class="py-4 text-xs text-fg opacity-80 leading-relaxed">
              Are you sure you want to exit?
            </Dialog.Description>

            <div class="flex justify-end gap-2 pt-2 border-t border-border">
              <button
                type="button"
                onClick={() => setOpen(false)}
                class="px-3 py-1.5 text-xs rounded border border-border bg-search-btn-bg hover:bg-[var(--theme-hover)] text-fg transition-colors cursor-pointer outline-none"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmClose}
                class="px-3 py-1.5 text-xs rounded bg-toast-border-error text-white hover:opacity-90 transition-opacity font-medium cursor-pointer outline-none"
              >
                Exit
              </button>
            </div>
          </Dialog.Content>
        </div>
      </Dialog.Portal>
    </Dialog>
  );
};
