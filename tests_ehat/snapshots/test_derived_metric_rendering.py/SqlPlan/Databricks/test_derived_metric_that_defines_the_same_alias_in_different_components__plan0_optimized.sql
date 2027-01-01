test_name: test_derived_metric_that_defines_the_same_alias_in_different_components
test_filename: test_derived_metric_rendering.py
docstring:
  Tests querying a derived metric which give the same alias to its components.
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    is_instant AS booking__is_instant
    , 1 AS __bookings
    , CASE WHEN is_instant THEN 1 ELSE 0 END AS __instant_bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_by_is_instant AS (
  SELECT
    booking__is_instant
    , SUM(__bookings) - 10 AS derived_shared_alias_1a
    , SUM(__instant_bookings) + 10 AS derived_shared_alias_2
  FROM fct_bookings_rows
  GROUP BY
    booking__is_instant
)

SELECT
  COALESCE(fct_bookings_by_is_instant.booking__is_instant, fct_bookings_by_is_instant_2.booking__is_instant) AS booking__is_instant
  , MAX(fct_bookings_by_is_instant.derived_shared_alias_1a) AS derived_shared_alias_1a
  , MAX(fct_bookings_by_is_instant_2.derived_shared_alias_2) AS derived_shared_alias_2
FROM fct_bookings_by_is_instant
FULL OUTER JOIN
  fct_bookings_by_is_instant fct_bookings_by_is_instant_2
ON
  fct_bookings_by_is_instant.booking__is_instant = fct_bookings_by_is_instant_2.booking__is_instant
GROUP BY
  COALESCE(fct_bookings_by_is_instant.booking__is_instant, fct_bookings_by_is_instant_2.booking__is_instant)
LIMIT 1
