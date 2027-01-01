test_name: test_nested_derived_metric
test_filename: test_derived_metric_rendering.py
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
    , CASE WHEN is_instant THEN 1 ELSE 0 END AS __instant_bookings
    , CASE WHEN referrer_id IS NOT NULL THEN 1 ELSE 0 END AS __referred_bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings) AS bookings
    , SUM(__instant_bookings) AS instant
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, fct_bookings_by_day_2 AS (
  SELECT
    metric_time__day
    , SUM(__referred_bookings) AS ref_bookings
    , SUM(__bookings) AS bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, non_referred_by_day AS (
  SELECT
    metric_time__day
    , (bookings - ref_bookings) * 1.0 / bookings AS non_referred
  FROM fct_bookings_by_day_2
)

, fct_bookings_and_non_referred_by_day AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(fct_bookings_by_day.metric_time__day, non_referred_by_day.metric_time__day) AS metric_time__day
    , MAX(fct_bookings_by_day.bookings) AS bookings
    , MAX(fct_bookings_by_day.instant) AS instant
    , MAX(non_referred_by_day.non_referred) AS non_referred
  FROM fct_bookings_by_day
  FULL OUTER JOIN
    non_referred_by_day
  ON
    fct_bookings_by_day.metric_time__day = non_referred_by_day.metric_time__day
  GROUP BY
    COALESCE(fct_bookings_by_day.metric_time__day, non_referred_by_day.metric_time__day)
)

SELECT
  metric_time__day
  , non_referred + (instant * 1.0 / bookings) AS instant_plus_non_referred_bookings_pct
FROM fct_bookings_and_non_referred_by_day
