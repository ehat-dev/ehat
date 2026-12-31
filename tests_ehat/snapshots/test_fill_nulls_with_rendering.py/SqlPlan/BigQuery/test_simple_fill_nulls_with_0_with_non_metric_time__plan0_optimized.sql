test_name: test_simple_fill_nulls_with_0_with_non_metric_time
test_filename: test_fill_nulls_with_rendering.py
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(paid_at, day) AS booking__paid_at__day
    , 1 AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
)

, bookings_fill_nulls_with_0_by_day AS (
  SELECT
    booking__paid_at__day
    , SUM(__bookings_fill_nulls_with_0) AS __bookings_fill_nulls_with_0
  FROM fct_bookings_rows
  GROUP BY
    booking__paid_at__day
)

SELECT
  booking__paid_at__day
  , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM bookings_fill_nulls_with_0_by_day
