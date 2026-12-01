"""Start Spark with the selected Iceberg catalog and warehouse configuration."""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Mapping

import pyspark
from pyspark.sql import SparkSession

from src.lakehouse import REPO_ROOT

SPARK_CONF_PATH = REPO_ROOT / "config/spark/lakehouse-native.conf"
JARS_DIR = REPO_ROOT / "tools" / "jars"
SPARK_CONF_ENV = "CDP_SPARK_CONF"
_ENV_PLACEHOLDER = re.compile(r"\$\{env:([A-Za-z_][A-Za-z0-9_]*)\}")


def default_conf_path() -> Path:
    override = os.environ.get(SPARK_CONF_ENV)
    return Path(override).expanduser().resolve() if override else SPARK_CONF_PATH


def load_properties(path: Path | None = None) -> dict[str, str]:
    """Read properties and expand ${env:NAME} placeholders before Spark starts."""
    conf_path = path or default_conf_path()
    if not conf_path.exists():
        raise FileNotFoundError(f"Spark properties file not found: {conf_path}")

    properties: dict[str, str] = {}
    for raw_line in conf_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition(" ")
        if not value:
            key, _, value = line.partition("=")
        properties[key.strip()] = value.strip()

    resolved: dict[str, str] = {}
    for key, value in properties.items():
        match = _ENV_PLACEHOLDER.fullmatch(value)
        if match:
            name = match.group(1)
            actual = os.environ.get(name)
            if not actual:
                print(
                    f"[session] skipping {key}: environment variable {name} is not set",
                    file=sys.stderr,
                )
                continue
            resolved[key] = actual
            continue
        resolved[key] = value
    return resolved


def install_jars() -> None:
    """Install jars directly to avoid locked Spark temp copies on Windows."""
    target_dir = Path(pyspark.__file__).resolve().parent / "jars"
    for source in _required_jars():
        destination = target_dir / source.name
        if not destination.exists() or destination.stat().st_size != source.stat().st_size:
            shutil.copy2(source, destination)


def _required_jars() -> list[Path]:
    if not JARS_DIR.exists():
        raise FileNotFoundError(f"Jars directory not found: {JARS_DIR}")

    required = (
        "iceberg-spark-runtime-3.5_2.12",
        "iceberg-aws-bundle",
        "postgresql",
    )
    found: list[Path] = []
    for stem in required:
        matches = sorted(JARS_DIR.glob(f"{stem}*.jar"))
        if not matches:
            raise FileNotFoundError(f"Missing jar for {stem} in {JARS_DIR}")
        found.append(matches[-1])
    return found


def build_session(
    app_name: str = "cdp-lakehouse",
    extra: Mapping[str, Any] | None = None,
    master: str = "local[4]",
    *,
    kafka: bool = False,
) -> SparkSession:
    """Apply the selected profile and any job-specific Spark overrides."""
    properties = load_properties()
    if kafka:
        connector = f"org.apache.spark:spark-sql-kafka-0-10_2.12:{pyspark.__version__}"
        packages = properties.get("spark.jars.packages")
        properties["spark.jars.packages"] = f"{packages},{connector}" if packages else connector
    if extra:
        properties.update({str(k): str(v) for k, v in extra.items()})

    install_jars()

    builder = SparkSession.builder.appName(app_name).master(master)
    for key, value in properties.items():
        builder = builder.config(key, value)

    session = builder.getOrCreate()
    session.sparkContext.setLogLevel("WARN")
    return session
