"""
Copyright (c) 2025-2026, RTE (https://www.rte-france.com)
See AUTHORS.md
SPDX-License-Identifier: MPL-2.0
This file is part of Twin-CR, a platform for real-time cyber-physical
co-simulation of power systems.
"""

import logging
import re
import tempfile
from pathlib import Path

import boto3
import toml

from src.export_clickhouse_tables import Clickhouse_Tables
from src.config import CONTEXT_BUCKET, ARCHIVE_BUCKET, S3_ENDPOINT, S3_ACCESS_KEY, S3_PRIVATE_KEY
from src.context.context_client import Context_Client


class S3_Client(Context_Client):
    def __init__(self):
        self.logger = self.init_logger()
        self.s3 = boto3.client("s3", region_name="garage")
        self.logger.info("Checking buckets availability")
        bucket_found = False
        all_buckets = self.s3.list_buckets()
        for bucket in all_buckets["Buckets"]:
            if bucket["Name"] == CONTEXT_BUCKET:
                bucket_found = True
            self.logger.info(bucket["Name"])
        if not bucket_found:
            raise Exception("Bucket not found")
        else:
            self.logger.info("Bucket found")

    def init_logger(self):
        logger: logging.Logger = logging.getLogger("configurator.client")
        logger.setLevel(logging.DEBUG)
        handler = logging.StreamHandler()
        formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        return logger

    def generate_sql_template(self, context_id, simulation_id, table_name):
        return f"""
            INSERT INTO FUNCTION s3(
                '{S3_ENDPOINT}/{ARCHIVE_BUCKET}/{context_id}/{simulation_id}/{table_name}.csv.gz',
                '{S3_ACCESS_KEY}',
                '{S3_PRIVATE_KEY}',
                'CSVWithNames',
                compression='gzip/gz'
            ) SELECT * FROM "{simulation_id}"."{table_name}" """

    def archive(self, clickhouse_client, context_id, simulation_id):
        # Contact click house and export all tables in export_clickhouse_tables in a dump
        failed = []
        for table in Clickhouse_Tables:
            query = self.generate_sql_template(context_id, simulation_id, table.name)
            try:
                response = clickhouse_client.raw_query(query=query)
                self.logger.info(f"Archived {table.name} in S3")
            except Exception as e:
                self.logger.error(f"Failed to execute query: {query, e}")
                failed.append(f"{table.name} ({e})")
        if failed:
            raise RuntimeError(f"Archive of {simulation_id} failed for {len(failed)} table(s): {'; '.join(failed)}")

    def init_context_and_scenario_files(self, clickhouse_client, context_id, scenario_id, simulation_id, config_path):
        paginator = self.s3.get_paginator("list_objects_v2")
        prefix = self.get_context_prefix(context_id)
        pages = paginator.paginate(Bucket=CONTEXT_BUCKET, Prefix=prefix)
        for page in pages:
            for obj in page["Contents"]:
                key = obj["Key"]
                if key.endswith("/"):
                    continue
                data = self.s3.get_object(Bucket=CONTEXT_BUCKET, Key=key)
                relative_key = key.removeprefix(prefix)
                self.logger.info(f"Uploading {relative_key}")
                try:
                    contents = data["Body"].read()
                    clickhouse_client.insert(
                        f"{simulation_id}.InputFiles",
                        [(relative_key, contents)],
                        column_names=["input_file", "content"]
                    )
                except Exception as e:
                    self.logger.error(e)

    def init_dynawo_file(self, clickhouse_client, context_id, scenario_id, simulation_id, config_path):
        config_key = self.get_context_prefix(context_id) + config_path
        with tempfile.NamedTemporaryFile(mode="w", suffix=".toml", delete=True) as tmp_config:
            self.s3.download_file(CONTEXT_BUCKET, config_key, tmp_config.name)
            config = toml.load(tmp_config.name)
        dynawo_version = config["master"]["dynawo_version"]
        dynawo_key = self.get_key_from_version(dynawo_version)
        version_prefix = dynawo_key.rsplit("/", 1)[0]
        for file_name, key in (
            ("dynawo.zip", dynawo_key),
            ("metadata.zip", f"{version_prefix}/metadata.zip"),
        ):
            self.logger.info(f"Downloading {file_name} for {dynawo_version}")
            archive_data = self.s3.get_object(Bucket=ARCHIVE_BUCKET, Key=key)
            contents = archive_data["Body"].read()
            clickhouse_client.insert(
                f"{simulation_id}.InputFiles",
                [(file_name, contents)],
                column_names=["input_file", "content"]
            )
            self.logger.info(f"Uploaded {file_name} to ClickHouse")

    def get_context_prefix(self, context_id):
        return f"CONTEXTS/{context_id}/DATA/"

    def get_key_from_version(self, dynawo_version):
        scope, version = parse_release(dynawo_version)
        dynawo_key = f"simulators/{scope}/{version}/{dynawo_version}.zip"
        return dynawo_key

### Dynawo S3 contract - duplicated from session-manager until we have proper package publishing

# Semver core: no leading zeros on numeric parts. The tag is optional.
SEMVER_CORE = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
TAG_CORE = r"(?:-([^/\\]+))?"
RELEASE_FILE_NAME = rf"dynawo(RTE)?v{SEMVER_CORE}{TAG_CORE}"
RELEASE_RE = re.compile(RELEASE_FILE_NAME)

def parse_release(dynawo_release: str) -> tuple[str, str]:
    """Return (scope, version) from a release name.

    >>> parse_release("dynawoRTEv1.6.0-rc1")
    ('RTE', 'v1.6.0-rc1')
    >>> parse_release("dynawov1.5.0")
    ('public', 'v1.5.0')
    """
    m = RELEASE_RE.fullmatch(dynawo_release or "")
    if not m:
        raise ValueError(
            f"Invalid dynawo_release {dynawo_release!r}. "
            "Expected dynawo[RTE]vX.Y.Z[-tag]")
    rte, major, minor, patch, tag = m.groups()
    scope = "RTE" if rte else "public"
    version = f"v{major}.{minor}.{patch}" + (f"-{tag}" if tag else "")
    return scope, version