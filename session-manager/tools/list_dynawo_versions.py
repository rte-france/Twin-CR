#!/usr/bin/env python3
"""
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
"""
from __future__ import annotations

import json
import logging
import sys

from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv
from fastapi import HTTPException

from backend.services.storage_service import StorageService

load_dotenv()

log = logging.getLogger("list_dynawo_versions")


def get_dynawo_versions() -> list[dict[str, object]]:
    storage_service = StorageService()
    return [
        item.model_dump(mode="json")
        for item in storage_service.list_dynawo_version()
    ]


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="[list_dynawo_versions] %(levelname)s: %(message)s",
    )

    try:
        print(json.dumps(get_dynawo_versions()))
    except (ClientError, BotoCoreError, HTTPException) as e:
        log.error("S3 error: %s", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
