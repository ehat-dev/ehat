test_name: test_limit_rows
test_filename: test_query_rendering.py
docstring:
  Tests a plan with a limit to the number of rows returned.
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  TIMESTAMP_TRUNC(ds, day) AS ds__day
  , SUM(1) AS bookings
FROM ***************************.fct_bookings
GROUP BY
  ds__day
LIMIT 1
