"""SQL relations for typed attribute breakdowns. All input values remain query data."""

# Validate before casting: malformed input must remain countable in the same snapshot.
_INTEGER_POINTS = """
    SELECT id, CASE WHEN raw ~ '^[+-]?[0-9]+$' AND pg_input_is_valid(raw, 'bigint')
                    THEN raw::numeric END AS point FROM raw_values
"""
_DATE_POINTS = """
    SELECT id, CASE WHEN day BETWEEN DATE '0001-01-01' AND DATE '9999-12-31' THEN day END AS point
    FROM (
        SELECT id, CASE WHEN pg_input_is_valid(stamp, 'timestamptz')
                        THEN (stamp::timestamptz AT TIME ZONE 'UTC')::date END AS day
        FROM (
            SELECT id, CASE
                WHEN raw ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN raw || 'T00:00:00Z'
                WHEN raw ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}([.][0-9]+)?)?(Z|[+-][0-9]{2}:[0-9]{2})?$'
                    THEN CASE WHEN raw ~ '(Z|[+-][0-9]{2}:[0-9]{2})$' THEN raw ELSE raw || 'Z' END
                END AS stamp FROM raw_values
        ) stamps
    ) days
"""
_INTEGER_RANGES = """
    SELECT id, low, low + width - 1 AS high FROM (
        SELECT id, minimum + div(point - minimum, width) * width AS low, width FROM points
        CROSS JOIN (SELECT min(point) AS minimum, div(max(point) - min(point), 12) + 1 AS width FROM points) bounds
        WHERE point IS NOT NULL
    ) bins
"""
_DATE_RANGES = """
    SELECT id, CASE WHEN monthly THEN date_trunc('month', point::timestamp)::date ELSE point END AS low,
        CASE WHEN monthly THEN (date_trunc('month', point::timestamp) + interval '1 month - 1 day')::date ELSE point END AS high
    FROM points CROSS JOIN (SELECT max(point) - min(point) > 90 AS monthly FROM points) bounds
    WHERE point IS NOT NULL
"""


def value_relations(data_type: str | None, ranged: bool) -> tuple[str, str]:
    """Return bucket membership SQL and the count of Macs with an unparsable typed answer."""
    exact = "bucket_members AS (SELECT id, value FROM members)"
    if data_type not in {"integer", "date"}:
        return exact, "0"
    points = _INTEGER_POINTS if data_type == "integer" else _DATE_POINTS
    prefix = f"raw_values AS (SELECT id, btrim(value #>> '{{}}') AS raw FROM members), points AS ({points}), "
    if ranged:
        bounds = _INTEGER_RANGES if data_type == "integer" else _DATE_RANGES
        buckets = f"""ranges AS ({bounds}), bucket_members AS (
            SELECT DISTINCT id, jsonb_build_object('from', low, 'to', high) AS value FROM ranges)"""
    else:
        buckets = exact
    return prefix + buckets, "(SELECT count(DISTINCT id) FROM points WHERE point IS NULL)"
