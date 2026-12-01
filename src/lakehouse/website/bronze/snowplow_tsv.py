"""Snowplow enriched TSV parsing for the Bronze layer.

Snowplow Enrich writes tab-separated rows with 131 columns and no header.
The column order is fixed by the Snowplow schema and is published in
``snowplow_analytics_sdk.event_transformer.ENRICHED_EVENT_FIELD_TYPES``.

Three facts drive the design of this module:

1. The row is **positional**. A record is split on tabs and each field is
   addressed by its index in the published column list. The column name never
   appears in the payload.

2. The ``contexts`` and ``unstruct_event`` fields carry **nested JSON**, not
   shredded columns. Reading them as JSON keeps the parsing independent from
   the SDK's naming rules (``unstruct_event_<vendor>_<name>_<model>``) and
   from any future schema model bump.

3. ANSI mode is on. Any out-of-range array access or bad cast aborts the
   whole batch, so the parser pads the field array and uses only
   ANSI-tolerant functions.

Everything is expressed as Spark SQL functions, so the job stays a single
Catalyst plan with no Python UDF.
"""

from __future__ import annotations

from pyspark.sql import Column
from pyspark.sql import functions as F
from pyspark.sql.types import ArrayType, MapType, StringType, StructField, StructType

#: Published column order of a Snowplow enriched TSV row.
SNOWPLOW_TSV_COLUMNS: list[str] = [
    "app_id", "platform", "etl_tstamp", "collector_tstamp", "dvce_created_tstamp",
    "event", "event_id", "txn_id", "name_tracker", "v_tracker", "v_collector",
    "v_etl", "user_id", "user_ipaddress", "user_fingerprint", "domain_userid",
    "domain_sessionidx", "network_userid", "geo_country", "geo_region",
    "geo_city", "geo_zipcode", "geo_latitude", "geo_longitude",
    "geo_region_name", "ip_isp", "ip_organization", "ip_domain", "ip_netspeed",
    "page_url", "page_title", "page_referrer", "page_urlscheme", "page_urlhost",
    "page_urlport", "page_urlpath", "page_urlquery", "page_urlfragment",
    "refr_urlscheme", "refr_urlhost", "refr_urlport", "refr_urlpath",
    "refr_urlquery", "refr_urlfragment", "refr_medium", "refr_source",
    "refr_term", "mkt_medium", "mkt_source", "mkt_term", "mkt_content",
    "mkt_campaign", "contexts", "se_category", "se_action", "se_label",
    "se_property", "se_value", "unstruct_event", "tr_orderid", "tr_affiliation",
    "tr_total", "tr_tax", "tr_shipping", "tr_city", "tr_state", "tr_country",
    "ti_orderid", "ti_sku", "ti_name", "ti_category", "ti_price", "ti_quantity",
    "pp_xoffset_min", "pp_xoffset_max", "pp_yoffset_min", "pp_yoffset_max",
    "useragent", "br_name", "br_family", "br_version", "br_type",
    "br_renderengine", "br_lang", "br_features_pdf", "br_features_flash",
    "br_features_java", "br_features_director", "br_features_quicktime",
    "br_features_realplayer", "br_features_windowsmedia", "br_features_gears",
    "br_features_silverlight", "br_cookies", "br_colordepth", "br_viewwidth",
    "br_viewheight", "os_name", "os_family", "os_manufacturer", "os_timezone",
    "dvce_type", "dvce_ismobile", "dvce_screenwidth", "dvce_screenheight",
    "doc_charset", "doc_width", "doc_height", "tr_currency", "tr_total_base",
    "tr_tax_base", "tr_shipping_base", "ti_currency", "ti_price_base",
    "base_currency", "geo_timezone", "mkt_clickid", "mkt_network", "etl_tags",
    "dvce_sent_tstamp", "refr_domain_userid", "refr_device_tstamp",
    "derived_contexts", "domain_sessionid", "derived_tstamp", "event_vendor",
    "event_name", "event_format", "event_version", "event_fingerprint",
    "true_tstamp",
]

#: Number of fields in an enriched row.
COLUMN_COUNT = len(SNOWPLOW_TSV_COLUMNS)

#: Column name to position in the TSV row.
COLUMN_INDEX: dict[str, int] = {name: index for index, name in enumerate(SNOWPLOW_TSV_COLUMNS)}

#: Nested JSON shape of the ``contexts`` field.
#
#: The contexts column is an *object*: a wrapper schema plus a list of
#: entities. Each entity carries its own schema and a flat payload map.
_CONTEXT_ENTITY = StructType([
    StructField("schema", StringType()),
    StructField("data", MapType(StringType(), StringType())),
])
_CONTEXT_ARRAY = ArrayType(_CONTEXT_ENTITY)
_CONTEXT_WRAPPER = StructType([
    StructField("schema", StringType()),
    StructField("data", _CONTEXT_ARRAY),
])

#: Enriched events can include milliseconds. The local fixtures use whole seconds.
_TS_FORMAT = "yyyy-MM-dd HH:mm:ss[.SSS]"


def _field(name: str) -> Column:
    """Return the Spark expression for one positional TSV field."""
    return F.element_at(F.col("_fields"), COLUMN_INDEX[name] + 1)


def _entity_map(contexts: Column, entity: str) -> Column:
    """Merge the payload maps of every entity of one kind.

    ``aggregate`` over the parsed array avoids nesting a generator inside
    another expression, which Spark rejects. Only the entities whose schema
    matches contribute, so the result holds exactly the keys of that entity.
    """
    # create_map() without arguments produces MAP<VOID, VOID>, which cannot be
    # merged with MAP<STRING, STRING>. Seed it with an explicit string pair.
    empty_map = F.create_map(F.lit(""), F.lit(""))
    return F.aggregate(
        contexts,
        empty_map,
        lambda acc, row: F.when(
            row["schema"].contains(f"/{entity}/"),
            F.map_concat(acc, row["data"]),
        ).otherwise(acc),
    )


def add_parsed_columns(frame, *, preserve=()):
    """Project a frame with a ``value`` column into flat Bronze columns.

    The input must have a ``value`` column holding the raw TSV row. The
    result keeps it as ``raw_tsv`` and carries the requested Kafka columns.
    """
    # Pad the split result so every positional lookup is in range even for a
    # truncated row.
    split = F.split(F.col("value"), "\t")
    padded = F.slice(
        F.concat(split, F.array_repeat(F.lit(""), COLUMN_COUNT)),
        1,
        COLUMN_COUNT,
    )

    contexts_json = _field("contexts")
    unstruct_json = _field("unstruct_event")

    contexts = F.from_json(contexts_json, _CONTEXT_WRAPPER)["data"]
    source_map = _entity_map(contexts, "source")
    session_map = _entity_map(contexts, "session")

    def entity_value(entity_map_col: Column, key: str) -> Column:
        # element_at on a MAP returns NULL for a missing key: not every event
        # carries a customer_id.
        return F.element_at(entity_map_col, F.lit(key))

    # The unstruct wrapper nests the payload twice: data.data.
    payload = F.get_json_object(unstruct_json, "$.data.data")
    event_schema = F.get_json_object(unstruct_json, "$.data.schema")

    return frame.withColumn("_fields", padded).select(
        *preserve,
        # Identity of the event.
        F.col("value").alias("raw_tsv"),
        _field("event_id").alias("event_id"),
        _field("event_name").alias("event_name"),
        _field("event_version").alias("event_version"),
        _field("event_format").alias("event_format"),
        _field("event_vendor").alias("event_vendor"),
        event_schema.alias("event_schema"),

        # Timestamps. collector_tstamp is the server receipt time, which is
        # the reliable one; dvce_created_tstamp mirrors the client clock and
        # can drift.
        F.try_to_timestamp(_field("collector_tstamp"), F.lit(_TS_FORMAT)).alias("event_time"),
        F.try_to_timestamp(_field("dvce_created_tstamp"), F.lit(_TS_FORMAT)).alias("client_event_time"),
        F.try_to_timestamp(_field("etl_tstamp"), F.lit(_TS_FORMAT)).alias("etl_tstamp"),

        # Tracker context.
        _field("app_id").alias("app_id"),
        _field("platform").alias("platform"),
        _field("name_tracker").alias("tracker_name"),
        _field("v_tracker").alias("tracker_version"),

        # Page context.
        _field("page_url").alias("url"),
        _field("page_title").alias("page_title"),
        _field("page_referrer").alias("referrer"),
        _field("useragent").alias("user_agent"),
        _field("user_ipaddress").alias("ip_address"),

        # Identity. user_id is the atomic Snowplow id and is NOT proof of an
        # authenticated customer (contract section 6).
        _field("user_id").alias("user_id"),
        entity_value(source_map, "anonymous_id").alias("anonymous_id"),
        entity_value(source_map, "customer_id").alias("customer_id"),
        entity_value(source_map, "run_id").alias("run_id"),
        entity_value(source_map, "persona").alias("persona"),
        entity_value(session_map, "session_id").alias("session_id"),
        _field("domain_sessionid").alias("domain_sessionid"),

        # Device and platform.
        _field("dvce_type").alias("device_type"),
        _field("os_name").alias("os_name"),
        _field("os_family").alias("os_family"),
        _field("br_name").alias("browser_name"),
        _field("br_family").alias("browser_family"),
        _field("br_version").alias("browser_version"),

        # Raw nested payloads, kept verbatim.
        payload.alias("payload"),
        contexts_json.alias("contexts"),
    )


def add_provenance(frame, *, topic: str | None = None, partition=None, offset=None,
                   timestamp=None, batch_id: str | None = None,
                   source_system: str = "snowplow_web"):
    """Add the provenance columns every Bronze table must carry (P3, P7)."""
    out = frame.withColumn("source_system", F.lit(source_system))
    if topic is not None:
        out = out.withColumn("kafka_topic", F.lit(topic))
    if partition is not None:
        out = out.withColumn("kafka_partition", partition.cast("int"))
    else:
        out = out.withColumn("kafka_partition", F.lit(None).cast("int"))
    if offset is not None:
        out = out.withColumn("kafka_offset", offset.cast("long"))
    else:
        out = out.withColumn("kafka_offset", F.lit(None).cast("long"))
    if timestamp is not None:
        out = out.withColumn("kafka_timestamp", timestamp.cast("timestamp"))
    else:
        out = out.withColumn("kafka_timestamp", F.lit(None).cast("timestamp"))
    out = out.withColumn("ingested_at", F.current_timestamp())
    if batch_id is not None:
        out = out.withColumn("batch_id", F.lit(batch_id))
    return out
