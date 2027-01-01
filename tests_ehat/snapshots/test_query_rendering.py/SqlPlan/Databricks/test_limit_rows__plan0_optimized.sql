test_name: test_limit_rows
test_filename: test_query_rendering.py
docstring:
  Tests a plan with a limit to the number of rows returned.
sql_engine: Databricks
---
-- Read Elements From Semantic Model 'bookings_source'
-- Metric Time Dimension 'ds'
SELECT
  DATE_TRUNC('day', ds) AS ds__day
  , SUM(1) AS bookings
FROM ***************************.fct_bookings
GROUP BY
  DATE_TRUNC('day', ds)
LIMIT 1
