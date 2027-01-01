test_name: test_simple_query_with_metric_time_dimension
test_filename: test_metric_time_dimension_to_sql.py
docstring:
  Tests building a query that uses simple-metric inputs defined from 2 different time dimensions.
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  SELECT
    1 AS __bookings
    , booking_value AS __booking_payments
    , DATE_TRUNC('day', ds) AS ds__day
    , DATE_TRUNC('day', paid_at) AS paid_at__day
  FROM ***************************.fct_bookings
)

, bookings_by_day AS (
  -- Metric Time Dimension 'ds'
  SELECT
    ds__day AS metric_time__day
    , SUM(__bookings) AS bookings
  FROM fct_bookings_rows
  GROUP BY
    ds__day
)

, booking_payments_by_day AS (
  -- Metric Time Dimension 'paid_at'
  SELECT
    paid_at__day AS metric_time__day
    , SUM(__booking_payments) AS booking_payments
  FROM fct_bookings_rows
  GROUP BY
    paid_at__day
)

SELECT
  COALESCE(bookings_by_day.metric_time__day, booking_payments_by_day.metric_time__day) AS metric_time__day
  , MAX(bookings_by_day.bookings) AS bookings
  , MAX(booking_payments_by_day.booking_payments) AS booking_payments
FROM bookings_by_day
FULL OUTER JOIN
  booking_payments_by_day
ON
  bookings_by_day.metric_time__day = booking_payments_by_day.metric_time__day
GROUP BY
  COALESCE(bookings_by_day.metric_time__day, booking_payments_by_day.metric_time__day)
