test_name: test_combine_output_node
test_filename: test_dataflow_to_sql_plan.py
docstring:
  Tests combining AggregateSimpleMetricInputsNode.
sql_engine: DuckDB
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  SELECT
    1 AS __bookings
    , CASE WHEN is_instant THEN 1 ELSE 0 END AS __instant_bookings
    , guest_id AS __bookers
    , is_instant
  FROM ***************************.fct_bookings
)

, bookings_by_is_instant AS (
  SELECT
    is_instant
    , SUM(__bookings) AS __bookings
  FROM fct_bookings_rows
  GROUP BY
    is_instant
)

, fct_bookings_by_is_instant AS (
  SELECT
    is_instant
    , SUM(__instant_bookings) AS __instant_bookings
    , COUNT(DISTINCT __bookers) AS __bookers
  FROM fct_bookings_rows
  GROUP BY
    is_instant
)

SELECT
  COALESCE(bookings_by_is_instant.is_instant, fct_bookings_by_is_instant.is_instant) AS is_instant
  , MAX(bookings_by_is_instant.__bookings) AS __bookings
  , COALESCE(MAX(fct_bookings_by_is_instant.__instant_bookings), 1) AS __instant_bookings
  , COALESCE(MAX(fct_bookings_by_is_instant.__bookers), 1) AS __bookers
FROM bookings_by_is_instant
FULL OUTER JOIN
  fct_bookings_by_is_instant
ON
  bookings_by_is_instant.is_instant = fct_bookings_by_is_instant.is_instant
GROUP BY
  COALESCE(bookings_by_is_instant.is_instant, fct_bookings_by_is_instant.is_instant)
