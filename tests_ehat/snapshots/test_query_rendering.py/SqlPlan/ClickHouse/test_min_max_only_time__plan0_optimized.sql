test_name: test_min_max_only_time
test_filename: test_query_rendering.py
docstring:
  Tests a min max only query with a time dimension.
sql_engine: ClickHouse
---
SELECT
  CASE WHEN COUNT(*) > 0 THEN MIN(booking__paid_at__day) END AS booking__paid_at__day__min
  , CASE WHEN COUNT(*) > 0 THEN MAX(booking__paid_at__day) END AS booking__paid_at__day__max
FROM (
  SELECT
    toStartOfDay(paid_at) AS booking__paid_at__day
  FROM ***************************.fct_bookings
  GROUP BY toStartOfDay(paid_at)
) distinct_day
SETTINGS join_use_nulls = 1
