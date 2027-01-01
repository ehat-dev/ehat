test_name: test_min_max_only_time_quarter
test_filename: test_query_rendering.py
docstring:
  Tests a min max only query with a time dimension and non-default granularity.
sql_engine: ClickHouse
---
SELECT
  CASE WHEN COUNT(*) > 0 THEN MIN(booking__paid_at__quarter) END AS booking__paid_at__quarter__min
  , CASE WHEN COUNT(*) > 0 THEN MAX(booking__paid_at__quarter) END AS booking__paid_at__quarter__max
FROM (
  SELECT
    toStartOfQuarter(paid_at) AS booking__paid_at__quarter
  FROM ***************************.fct_bookings
  GROUP BY toStartOfQuarter(paid_at)
) distinct_quarter
SETTINGS join_use_nulls = 1
