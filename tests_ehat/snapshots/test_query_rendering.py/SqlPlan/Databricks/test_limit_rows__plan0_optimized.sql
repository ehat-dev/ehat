test_name: test_limit_rows
test_filename: test_query_rendering.py
docstring:
  Tests a plan with a limit to the number of rows returned.
sql_engine: Databricks
---
SELECT
  ds__day
  , SUM(__bookings) AS bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS ds__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
) fct_bookings_rows
GROUP BY
  ds__day
LIMIT 1
