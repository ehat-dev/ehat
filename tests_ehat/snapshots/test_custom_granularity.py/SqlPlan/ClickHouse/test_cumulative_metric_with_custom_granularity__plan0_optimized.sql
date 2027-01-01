test_name: test_cumulative_metric_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: ClickHouse
---
SELECT
  metric_time__alien_day
  , trailing_2_months_revenue
FROM (
  SELECT
    metric_time__alien_day
    , AVG(__revenue) OVER (PARTITION BY metric_time__alien_day) AS trailing_2_months_revenue
  FROM (
    SELECT
      subq_19.alien_day AS metric_time__alien_day
      , subq_18.ds AS metric_time__day
      , SUM(subq_16.__revenue) AS __revenue
    FROM ***************************.mf_time_spine subq_18
    INNER JOIN (
      SELECT
        toStartOfDay(created_at) AS metric_time__day
        , SUM(revenue) AS __revenue
      FROM ***************************.fct_revenue revenue_src_28000
      GROUP BY
        toStartOfDay(created_at)
    ) subq_16
    ON
      (
        subq_16.metric_time__day <= subq_18.ds
      ) AND (
        subq_16.metric_time__day > addMonths(subq_18.ds, -2)
      )
    LEFT OUTER JOIN
      ***************************.mf_time_spine subq_19
    ON
      subq_18.ds = subq_19.ds
    GROUP BY
      subq_19.alien_day
      , subq_18.ds
  ) subq_22
) subq_25
GROUP BY
  metric_time__alien_day
  , trailing_2_months_revenue
SETTINGS join_use_nulls = 1
