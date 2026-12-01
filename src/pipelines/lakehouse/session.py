"""Shared Spark session factory for the Iceberg lakehouse.

Reads ``config/spark/lakehouse.conf`` and starts a local Spark session wired to
the JDBC catalog (PostgreSQL) and the S3-compatible object storage (MinIO).

The three jars Iceberg needs are shipped in ``tools/jars`` and added to the
classpath explicitly:

* ``iceberg-spark-runtime-3.5_2.12`` - the Iceberg engine for Spark 3.5
* ``iceberg-aws-bundle``              - ``S3FileIO`` for object storage
* ``postgresql``                      - JDBC driver for the catalog
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Mapping

import pyspark
from pyspark.sql import SparkSession

REPO_ROOT = Path(__file__).resolve().parents[3]
SPARK_CONF_PATH = REPO_ROOT / "config" / "spark" / "lakehouse.conf"
JARS_DIR = REPO_ROOT / "tools" / "jars"

#: Catalog name used in SQL, e.g. ``cdp.bronze.rees46_events``.
CATALOG = "cdp"

#: Environment variable that selects an alternative properties file. The S3
#: build uses it to switch from the local MinIO config to the AWS one.
SPARK_CONF_ENV = "CDP_SPARK_CONF"

#: ``${env:NAME}`` placeholders are resolved against the process environment.
#: Spark itself does not expand them when a value is set through
#: ``SparkSession.builder.config``, so the expansion happens here.
_ENV_PLACEHOLDER = re.compile(r"\$\{env:([A-Za-z_][A-Za-z0-9_]*)\}")


def default_conf_path() -> Path:
    """Return the properties file the session should use.

    ``CDP_SPARK_CONF`` wins over the default so a single script can run
    against the local MinIO stack or against AWS S3 without code changes.
    """
    override = os.environ.get(SPARK_CONF_ENV)
    if override:
        return Path(override).expanduser().resolve()
    return SPARK_CONF_PATH


def load_properties(path: Path | None = None) -> dict[str, str]:
    """Parse a Spark properties file into a plain dict.

    ``${env:NAME}`` placeholders are replaced with the value of the
    environment variable ``NAME``. A placeholder whose variable is not set is
    dropped together with its property, so a missing credential fails loudly
    at the first S3 call instead of silently authenticating as anonymous.
    """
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


def install_jars() -> list[str]:
    """Copy the Iceberg/AWS/PostgreSQL jars into the PySpark jars directory.

    PySpark builds its classpath from ``pyspark/jars``. Putting the jars
    there avoids ``spark.jars``, which copies every jar into the session temp
    directory and then fails to delete it on Windows because the JVM still
    holds the files open.
    """
    target_dir = Path(pyspark.__file__).resolve().parent / "jars"
    installed: list[str] = []
    for source in _required_jars():
        destination = target_dir / source.name
        if not destination.exists() or destination.stat().st_size != source.stat().st_size:
            shutil.copy2(source, destination)
        installed.append(str(destination))
    return installed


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


def jar_paths() -> list[str]:
    """Return the Iceberg/AWS/PostgreSQL jars that must be on the classpath."""
    return [str(path) for path in _required_jars()]


def build_session(
    app_name: str = "cdp-lakehouse",
    extra: Mapping[str, Any] | None = None,
    master: str = "local[4]",
    *,
    kafka: bool = False,
) -> SparkSession:
    """Create a Spark session configured for the lakehouse.

    ``extra`` overrides any property from ``lakehouse.conf`` and is the hook
    used by tests and by the ingestion jobs to tweak memory settings.
    """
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
