test_name: test_metric_time_filter_with_two_targets
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimization for a simple metric time predicate through a single join.

  This is currently a no-op for the pushdown optimizer.
  TODO: support metric time pushdown
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_with_dim_listings_latest AS (
  SELECT
    fct_bookings_rows.metric_time__day AS metric_time__day
    , dim_listings_latest.country AS listing__country_latest
    , fct_bookings_rows.__bookings AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_rows.listing = dim_listings_latest.listing_id
)

, filtered_fct_bookings AS (
  SELECT
    bookings AS __bookings
    , listing__country_latest
  FROM fct_bookings_with_dim_listings_latest
  WHERE metric_time__day = '2024-01-01'
)

SELECT
  listing__country_latest
  , SUM(__bookings) AS bookings
FROM filtered_fct_bookings
GROUP BY
  listing__country_latest
SETTINGS join_use_nulls = 1
