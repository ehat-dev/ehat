test_name: test_derived_metric_with_offset_to_grain
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH am_2_cte AS (
  SELECT
    metric_time__day
    , SUM(__bookings) AS __bookings
  FROM (
    SELECT
      toStartOfDay(ds) AS metric_time__day
      , 1 AS __bookings
    FROM ***************************.fct_bookings bookings_source_src_28000
  ) subq_21
  GROUP BY
    metric_time__day
)

SELECT
  metric_time__day AS metric_time__day
  , bookings - bookings_at_start_of_month AS bookings_growth_since_start_of_month
FROM (
  SELECT
    COALESCE(am_2_cte.metric_time__day, subq_30.metric_time__day) AS metric_time__day
    , MAX(am_2_cte.__bookings) AS bookings
    , MAX(subq_30.bookings_at_start_of_month) AS bookings_at_start_of_month
  FROM am_2_cte
  FULL OUTER JOIN (
    SELECT
      time_spine_src_28006.ds AS metric_time__day
      , am_2_cte.__bookings AS bookings_at_start_of_month
    FROM ***************************.mf_time_spine time_spine_src_28006
    INNER JOIN
      am_2_cte
    ON
      toStartOfMonth(time_spine_src_28006.ds) = am_2_cte.metric_time__day
  ) subq_30
  ON
    am_2_cte.metric_time__day = subq_30.metric_time__day
  GROUP BY
    COALESCE(am_2_cte.metric_time__day, subq_30.metric_time__day)
) subq_31
SETTINGS join_use_nulls = 1
