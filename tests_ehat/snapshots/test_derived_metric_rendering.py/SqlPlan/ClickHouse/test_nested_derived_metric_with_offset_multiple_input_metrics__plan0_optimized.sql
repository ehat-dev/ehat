test_name: test_nested_derived_metric_with_offset_multiple_input_metrics
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH am_2_cte AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , SUM(booking_value) AS __booking_value
  FROM ***************************.fct_bookings bookings_source_src_28000
  GROUP BY
    toStartOfDay(ds)
)

SELECT
  metric_time__day AS metric_time__day
  , booking_fees - booking_fees_start_of_month AS booking_fees_since_start_of_month
FROM (
  SELECT
    COALESCE(subq_26.metric_time__day, subq_34.metric_time__day) AS metric_time__day
    , MAX(subq_26.booking_fees) AS booking_fees
    , MAX(subq_34.booking_fees_start_of_month) AS booking_fees_start_of_month
  FROM (
    SELECT
      metric_time__day
      , booking_value * 0.05 AS booking_fees
    FROM (
      SELECT
        metric_time__day
        , __booking_value AS booking_value
      FROM am_2_cte
    ) subq_25
  ) subq_26
  FULL OUTER JOIN (
    SELECT
      time_spine_src_28006.ds AS metric_time__day
      , subq_29.booking_fees_start_of_month AS booking_fees_start_of_month
    FROM ***************************.mf_time_spine time_spine_src_28006
    INNER JOIN (
      SELECT
        metric_time__day
        , booking_value * 0.05 AS booking_fees_start_of_month
      FROM (
        SELECT
          metric_time__day
          , __booking_value AS booking_value
        FROM am_2_cte
      ) subq_28
    ) subq_29
    ON
      toStartOfMonth(time_spine_src_28006.ds) = subq_29.metric_time__day
  ) subq_34
  ON
    subq_26.metric_time__day = subq_34.metric_time__day
  GROUP BY
    COALESCE(subq_26.metric_time__day, subq_34.metric_time__day)
) subq_35
SETTINGS join_use_nulls = 1
