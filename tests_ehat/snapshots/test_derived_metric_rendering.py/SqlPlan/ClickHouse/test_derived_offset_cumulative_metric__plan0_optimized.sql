test_name: test_derived_offset_cumulative_metric
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH sma_28009_cte AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , guest_id AS __bookers
  FROM ***************************.fct_bookings bookings_source_src_28000
)

SELECT
  metric_time__day AS metric_time__day
  , every_2_days_bookers_2_days_ago AS every_2_days_bookers_2_days_ago
FROM (
  SELECT
    time_spine_src_28006.ds AS metric_time__day
    , subq_25.__bookers AS every_2_days_bookers_2_days_ago
  FROM ***************************.mf_time_spine time_spine_src_28006
  INNER JOIN (
    SELECT
      subq_19.ds AS metric_time__day
      , COUNT(DISTINCT sma_28009_cte.__bookers) AS __bookers
    FROM ***************************.mf_time_spine subq_19
    INNER JOIN (
      SELECT
        metric_time__day
      FROM sma_28009_cte
      GROUP BY
        metric_time__day
    ) subq_21
    ON
      (
        subq_21.metric_time__day <= subq_19.ds
      ) AND (
        subq_21.metric_time__day > addDays(subq_19.ds, -2)
      )
    INNER JOIN
      sma_28009_cte
    ON
      subq_21.metric_time__day = sma_28009_cte.metric_time__day
    GROUP BY
      subq_19.ds
  ) subq_25
  ON
    addDays(time_spine_src_28006.ds, -2) = subq_25.metric_time__day
) subq_32
SETTINGS join_use_nulls = 1
