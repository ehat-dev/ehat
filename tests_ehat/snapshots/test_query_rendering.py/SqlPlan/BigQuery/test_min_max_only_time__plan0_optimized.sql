test_name: test_min_max_only_time
test_filename: test_query_rendering.py
docstring:
  Tests a min max only query with a time dimension.
sql_engine: BigQuery
---
-- Calculate min and max
SELECT
  MIN(booking__paid_at__day) AS booking__paid_at__day__min
  , MAX(booking__paid_at__day) AS booking__paid_at__day__max
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  SELECT
    TIMESTAMP_TRUNC(paid_at, day) AS booking__paid_at__day
  FROM ***************************.fct_bookings
  GROUP BY
    booking__paid_at__day
) distinct_day
