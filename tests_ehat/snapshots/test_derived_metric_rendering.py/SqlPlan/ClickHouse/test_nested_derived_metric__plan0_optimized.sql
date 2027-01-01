test_name: test_nested_derived_metric
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH fct_bookings_by_day AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , COUNT(referrer_id) AS ref_bookings
    , SUM(1) AS bookings
    , SUM(CASE WHEN is_instant THEN 1 ELSE 0 END) AS __instant_bookings
  FROM ***************************.fct_bookings
  GROUP BY
    toStartOfDay(ds)
)

, fct_bookings_by_day_2 AS (
  SELECT
    metric_time__day
    , bookings
    , (bookings - ref_bookings) * 1.0 / bookings AS non_referred
  FROM fct_bookings_by_day
)

SELECT
  COALESCE(fct_bookings_by_day_2.metric_time__day, fct_bookings_by_day.metric_time__day) AS metric_time__day
  , MAX(fct_bookings_by_day_2.non_referred) + (MAX(fct_bookings_by_day.__instant_bookings) * 1.0 / MAX(fct_bookings_by_day_2.bookings)) AS instant_plus_non_referred_bookings_pct
FROM fct_bookings_by_day_2
FULL OUTER JOIN
  fct_bookings_by_day
ON
  fct_bookings_by_day_2.metric_time__day = fct_bookings_by_day.metric_time__day
GROUP BY
  COALESCE(fct_bookings_by_day_2.metric_time__day, fct_bookings_by_day.metric_time__day)
SETTINGS join_use_nulls = 1
