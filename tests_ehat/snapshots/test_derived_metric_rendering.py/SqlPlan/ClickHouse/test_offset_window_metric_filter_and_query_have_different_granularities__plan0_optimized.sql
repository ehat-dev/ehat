test_name: test_offset_window_metric_filter_and_query_have_different_granularities
test_filename: test_derived_metric_rendering.py
docstring:
  Test a query where an offset window metric is queried with one granularity and filtered by a different one.
sql_engine: ClickHouse
---
WITH sma_28009_cte AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , toStartOfMonth(ds) AS metric_time__month
    , booking_value AS __booking_value
    , guest_id AS __bookers
  FROM ***************************.fct_bookings bookings_source_src_28000
)

SELECT
  metric_time__month AS metric_time__month
  , booking_value * 0.05 / bookers AS booking_fees_last_week_per_booker_this_week
FROM (
  SELECT
    COALESCE(subq_37.metric_time__month, subq_43.metric_time__month) AS metric_time__month
    , MAX(subq_37.booking_value) AS booking_value
    , MAX(subq_43.bookers) AS bookers
  FROM (
    SELECT
      subq_31.metric_time__month AS metric_time__month
      , SUM(sma_28009_cte.__booking_value) AS booking_value
    FROM (
      SELECT
        metric_time__day
        , metric_time__month
      FROM (
        SELECT
          ds AS metric_time__day
          , toStartOfMonth(ds) AS metric_time__month
        FROM ***************************.mf_time_spine time_spine_src_28006
      ) subq_30
      WHERE metric_time__day = '2020-01-01'
    ) subq_31
    INNER JOIN
      sma_28009_cte
    ON
      addDays(subq_31.metric_time__day, -7) = sma_28009_cte.metric_time__day
    GROUP BY
      subq_31.metric_time__month
  ) subq_37
  FULL OUTER JOIN (
    SELECT
      metric_time__month
      , COUNT(DISTINCT __bookers) AS bookers
    FROM (
      SELECT
        bookers AS __bookers
        , metric_time__month
      FROM (
        SELECT
          metric_time__day
          , metric_time__month
          , __bookers AS bookers
        FROM sma_28009_cte
      ) subq_39
      WHERE metric_time__day = '2020-01-01'
    ) subq_40
    GROUP BY
      metric_time__month
  ) subq_43
  ON
    subq_37.metric_time__month = subq_43.metric_time__month
  GROUP BY
    COALESCE(subq_37.metric_time__month, subq_43.metric_time__month)
) subq_44
SETTINGS join_use_nulls = 1
