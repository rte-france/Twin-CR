/*
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
*/

import { UserBadge } from "@/features/auth";
import { CloseDialog } from "./CloseDialog";

export const RightMenu = () => {
  return (
    <div class="flex items-center gap-x-4 pr-2">
      <UserBadge />
      <CloseDialog />
    </div>
  );
};
