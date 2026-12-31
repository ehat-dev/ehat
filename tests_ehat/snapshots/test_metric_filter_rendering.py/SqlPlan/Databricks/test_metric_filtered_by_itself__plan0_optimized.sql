test_name: test_metric_filtered_by_itself
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a query for a metric that filters by the same metric.
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , guest_id AS __bookers
  FROM ***************************.fct_bookings
)

, fct_bookings_rows_2 AS (
  SELECT
    listing
    , __bookers
  FROM fct_bookings_rows
)

, bookers_by_listing AS (
  SELECT
    listing
    , COUNT(DISTINCT __bookers) AS listing__bookers
  FROM fct_bookings_rows
  GROUP BY
    listing
)

, fct_bookings_with_bookers_by_listing AS (
  SELECT
    bookers_by_listing.listing__bookers AS listing__bookers
    , fct_bookings_rows_2.__bookers AS bookers
  FROM fct_bookings_rows_2
  LEFT OUTER JOIN
    bookers_by_listing
  ON
    fct_bookings_rows_2.listing = bookers_by_listing.listing
)

SELECT
  COUNT(DISTINCT bookers) AS bookers
FROM fct_bookings_with_bookers_by_listing
WHERE listing__bookers > 1.00
