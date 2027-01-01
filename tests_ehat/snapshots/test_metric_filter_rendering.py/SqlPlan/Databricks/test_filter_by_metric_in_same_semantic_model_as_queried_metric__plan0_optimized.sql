test_name: test_filter_by_metric_in_same_semantic_model_as_queried_metric
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a query with a simple metric in the query-level where filter.
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    guest_id AS guest
    , booking_value AS __booking_value
    , guest_id AS __bookers
  FROM ***************************.fct_bookings
)

, booking_value_by_guest AS (
  SELECT
    guest
    , SUM(__booking_value) AS guest__booking_value
  FROM fct_bookings_rows
  GROUP BY
    guest
)

SELECT
  COUNT(DISTINCT fct_bookings_rows.__bookers) AS bookers
FROM fct_bookings_rows
LEFT OUTER JOIN
  booking_value_by_guest
ON
  fct_bookings_rows.guest = booking_value_by_guest.guest
WHERE COALESCE(booking_value_by_guest.guest__booking_value, CASE
  WHEN fct_bookings_rows.guest IS NULL
    THEN NULL
  ELSE 0
END) > 1.00
