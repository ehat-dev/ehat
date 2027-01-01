test_name: test_limit_rows
test_filename: test_query_rendering.py
docstring:
  Tests a plan with a limit to the number of rows returned.
sql_engine: ClickHouse
---
SELECT
  toStartOfDay(ds) AS ds__day
  , SUM(1) AS bookings
FROM ***************************.fct_bookings bookings_source_src_28000
GROUP BY
  toStartOfDay(ds)
LIMIT 1
SETTINGS join_use_nulls = 1
