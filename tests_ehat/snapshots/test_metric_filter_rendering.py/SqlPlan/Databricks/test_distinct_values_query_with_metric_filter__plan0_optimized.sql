test_name: test_distinct_values_query_with_metric_filter
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a distinct values query with a metric in the query-level where filter.
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_by_listing AS (
  SELECT
    listing
    , SUM(__bookings) AS listing__bookings
  FROM fct_bookings_rows
  GROUP BY
    listing
)

, bookings_by_listing_2 AS (
  SELECT
    dim_lux_listing_id_mapping.listing_id AS listing
    , bookings_by_listing.listing__bookings AS listing__bookings
  FROM ***************************.dim_lux_listing_id_mapping
  FULL OUTER JOIN
    bookings_by_listing
  ON
    dim_lux_listing_id_mapping.listing_id = bookings_by_listing.listing
)

SELECT
  listing
FROM bookings_by_listing_2
WHERE listing__bookings > 2
GROUP BY
  listing
