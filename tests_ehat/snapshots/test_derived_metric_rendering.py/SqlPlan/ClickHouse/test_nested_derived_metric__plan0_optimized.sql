test_name: test_nested_derived_metric
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH fct_bookings_by_day AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , SUM(1) AS __bookings
    , SUM(CASE WHEN is_instant THEN 1 ELSE 0 END) AS __instant_bookings
  FROM ***************************.fct_bookings
  GROUP BY
    toStartOfDay(ds)
)

, fct_bookings_by_day_2 AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , COUNT(referrer_id) AS ref_bookings
    , SUM(1) AS bookings
  FROM ***************************.fct_bookings
  GROUP BY
    toStartOfDay(ds)
)

, non_referred_by_day AS (
  SELECT
    metric_time__day
    , (bookings - ref_bookings) * 1.0 / bookings AS non_referred
  FROM fct_bookings_by_day_2
)

, fct_bookings_and_non_referred_by_day AS (
  SELECT
    COALESCE(fct_bookings_by_day.metric_time__day, non_referred_by_day.metric_time__day) AS metric_time__day
    , MAX(fct_bookings_by_day.__bookings) AS bookings
    , MAX(fct_bookings_by_day.__instant_bookings) AS instant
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
SETTINGS join_use_nulls = 1
