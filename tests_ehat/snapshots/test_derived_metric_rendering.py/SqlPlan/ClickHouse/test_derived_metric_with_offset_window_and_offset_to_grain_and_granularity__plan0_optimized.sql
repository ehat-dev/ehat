test_name: test_derived_metric_with_offset_window_and_offset_to_grain_and_granularity
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH sma_28009_cte AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings bookings_source_src_28000
)

, pfe_9_cte AS (
  SELECT
    ds AS metric_time__day
    , toStartOfYear(ds) AS metric_time__year
  FROM ***************************.mf_time_spine time_spine_src_28006
)

SELECT
  metric_time__year AS metric_time__year
  , month_start_bookings - bookings_1_month_ago AS bookings_month_start_compared_to_1_month_prior
FROM (
  SELECT
    COALESCE(subq_40.metric_time__year, subq_47.metric_time__year) AS metric_time__year
    , MAX(subq_40.month_start_bookings) AS month_start_bookings
    , MAX(subq_47.bookings_1_month_ago) AS bookings_1_month_ago
  FROM (
    SELECT
      pfe_9_cte.metric_time__year AS metric_time__year
      , SUM(sma_28009_cte.__bookings) AS month_start_bookings
    FROM pfe_9_cte
    INNER JOIN
      sma_28009_cte
    ON
      toStartOfMonth(pfe_9_cte.metric_time__day) = sma_28009_cte.metric_time__day
    WHERE pfe_9_cte.metric_time__year = pfe_9_cte.metric_time__day
    GROUP BY
      pfe_9_cte.metric_time__year
  ) subq_40
  FULL OUTER JOIN (
    SELECT
      pfe_9_cte.metric_time__year AS metric_time__year
      , SUM(sma_28009_cte.__bookings) AS bookings_1_month_ago
    FROM pfe_9_cte
    INNER JOIN
      sma_28009_cte
    ON
      pfe_9_cte.metric_time__day = (addMonths(sma_28009_cte.metric_time__day, 1))
    GROUP BY
      pfe_9_cte.metric_time__year
  ) subq_47
  ON
    subq_40.metric_time__year = subq_47.metric_time__year
  GROUP BY
    COALESCE(subq_40.metric_time__year, subq_47.metric_time__year)
) subq_48
SETTINGS join_use_nulls = 1
