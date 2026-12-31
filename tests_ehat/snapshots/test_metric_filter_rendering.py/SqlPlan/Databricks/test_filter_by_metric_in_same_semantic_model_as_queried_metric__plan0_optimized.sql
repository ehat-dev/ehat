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

, fct_bookings_rows_2 AS (
  SELECT
    guest
    , __bookers
  FROM fct_bookings_rows
)

, booking_value_by_guest AS (
  SELECT
    guest
    , SUM(__booking_value) AS guest__booking_value
  FROM fct_bookings_rows
  GROUP BY
    guest
)

, fct_bookings_with_booking_value_by_guest AS (
  SELECT
    booking_value_by_guest.guest__booking_value AS guest__booking_value
    , fct_bookings_rows_2.__bookers AS bookers
  FROM fct_bookings_rows_2
  LEFT OUTER JOIN
    booking_value_by_guest
  ON
    fct_bookings_rows_2.guest = booking_value_by_guest.guest
)

SELECT
  COUNT(DISTINCT bookers) AS bookers
FROM fct_bookings_with_booking_value_by_guest
WHERE guest__booking_value > 1.00
