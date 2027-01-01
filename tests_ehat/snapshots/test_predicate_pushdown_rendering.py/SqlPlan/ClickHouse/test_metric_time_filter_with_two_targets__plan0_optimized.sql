test_name: test_metric_time_filter_with_two_targets
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimization for a simple metric time predicate through a single join.

  This is currently a no-op for the pushdown optimizer.
  TODO: support metric time pushdown
sql_engine: ClickHouse
---
SELECT
  listings_latest_src_28000.country AS listing__country_latest
  , SUM(subq_12.__bookings) AS bookings
FROM (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings bookings_source_src_28000
) subq_12
LEFT OUTER JOIN
  ***************************.dim_listings_latest listings_latest_src_28000
ON
  subq_12.listing = listings_latest_src_28000.listing_id
WHERE subq_12.metric_time__day = '2024-01-01'
GROUP BY
  listings_latest_src_28000.country
SETTINGS join_use_nulls = 1
