test_name: test_cumulative_fill_nulls
test_filename: test_fill_nulls_with_rendering.py
sql_engine: BigQuery
---
-- Compute Metrics via Expressions
-- Compute Metrics via Expressions
-- Write to DataTable
WITH sma_28009_cte AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , guest_id AS __bookers_fill_nulls_with_0_join_to_timespine
  FROM ***************************.fct_bookings bookings_source_src_28000
)

SELECT
  metric_time__day AS metric_time__day
  , COALESCE(__bookers_fill_nulls_with_0_join_to_timespine, 0) AS every_two_days_bookers_fill_nulls_with_0
FROM (
  -- Join to Time Spine Dataset
  SELECT
    time_spine_src_28006.ds AS metric_time__day
    , subq_24.__bookers_fill_nulls_with_0_join_to_timespine AS __bookers_fill_nulls_with_0_join_to_timespine
  FROM ***************************.mf_time_spine time_spine_src_28006
  LEFT OUTER JOIN (
    -- Join Self Over Time Range
    -- Select: ['__bookers_fill_nulls_with_0_join_to_timespine', 'metric_time__day']
    -- Select: ['__bookers_fill_nulls_with_0_join_to_timespine', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      subq_18.ds AS metric_time__day
      , COUNT(DISTINCT sma_28009_cte.__bookers_fill_nulls_with_0_join_to_timespine) AS __bookers_fill_nulls_with_0_join_to_timespine
    FROM ***************************.mf_time_spine subq_18
    INNER JOIN (
      -- Read From CTE For node_id=sma_28009
      -- Select: ['metric_time__day']
      SELECT
        metric_time__day
      FROM sma_28009_cte
      GROUP BY
        metric_time__day
    ) subq_20
    ON
      (
        subq_20.metric_time__day <= subq_18.ds
      ) AND (
        subq_20.metric_time__day > DATE_SUB(CAST(subq_18.ds AS DATETIME), INTERVAL 2 day)
      )
    INNER JOIN
      sma_28009_cte
    ON
      subq_20.metric_time__day = sma_28009_cte.metric_time__day
    GROUP BY
      metric_time__day
  ) subq_24
  ON
    time_spine_src_28006.ds = subq_24.metric_time__day
) subq_29
