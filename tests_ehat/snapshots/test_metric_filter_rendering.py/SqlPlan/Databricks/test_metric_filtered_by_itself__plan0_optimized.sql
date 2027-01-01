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

, bookers_by_listing AS (
  SELECT
    listing
    , COUNT(DISTINCT __bookers) AS listing__bookers
  FROM fct_bookings_rows
  GROUP BY
    listing
)

SELECT
  COUNT(DISTINCT fct_bookings_rows.__bookers) AS bookers
FROM fct_bookings_rows
LEFT OUTER JOIN
  bookers_by_listing
ON
  fct_bookings_rows.listing = bookers_by_listing.listing
WHERE COALESCE(bookers_by_listing.listing__bookers, CASE
  WHEN fct_bookings_rows.listing IS NULL
    THEN NULL
  ELSE 0
END) > 1.00
