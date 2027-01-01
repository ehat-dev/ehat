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

, shared_alias_by_is_instant AS (
  SELECT
    booking__is_instant
    , SUM(__bookings) AS shared_alias
  FROM fct_bookings_rows
  GROUP BY
    booking__is_instant
)

, derived_shared_alias_1a_by_is_instant AS (
  SELECT
    booking__is_instant
    , shared_alias - 10 AS derived_shared_alias_1a
  FROM shared_alias_by_is_instant
)

, shared_alias_by_is_instant_2 AS (
  SELECT
    booking__is_instant
    , SUM(__instant_bookings) AS shared_alias
  FROM fct_bookings_rows
  GROUP BY
    booking__is_instant
)

, derived_shared_alias_2_by_is_instant AS (
  SELECT
    booking__is_instant
    , shared_alias + 10 AS derived_shared_alias_2
  FROM shared_alias_by_is_instant_2
)

SELECT
  COALESCE(derived_shared_alias_1a_by_is_instant.booking__is_instant, derived_shared_alias_2_by_is_instant.booking__is_instant) AS booking__is_instant
  , MAX(derived_shared_alias_1a_by_is_instant.derived_shared_alias_1a) AS derived_shared_alias_1a
  , MAX(derived_shared_alias_2_by_is_instant.derived_shared_alias_2) AS derived_shared_alias_2
FROM derived_shared_alias_1a_by_is_instant
FULL OUTER JOIN
  derived_shared_alias_2_by_is_instant
ON
  derived_shared_alias_1a_by_is_instant.booking__is_instant = derived_shared_alias_2_by_is_instant.booking__is_instant
GROUP BY
  COALESCE(derived_shared_alias_1a_by_is_instant.booking__is_instant, derived_shared_alias_2_by_is_instant.booking__is_instant)
LIMIT 1
