test_name: test_derived_offset_cumulative_metric
test_filename: test_derived_metric_rendering.py
sql_engine: Databricks
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH sma_28009_cte AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , guest_id AS __bookers
  FROM ***************************.fct_bookings bookings_source_src_28000
)

SELECT
  metric_time__day AS metric_time__day
  , every_2_days_bookers_2_days_ago AS every_2_days_bookers_2_days_ago
FROM (
  -- Join to Time Spine Dataset
  -- Compute Metrics via Expressions
  -- Compute Metrics via Expressions
  SELECT
    time_spine_src_28006.ds AS metric_time__day
    , subq_25.__bookers AS every_2_days_bookers_2_days_ago
  FROM ***************************.mf_time_spine time_spine_src_28006
  INNER JOIN (
    -- Join Self Over Time Range
    -- Select: ['__bookers', 'metric_time__day']
    -- Select: ['__bookers', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      subq_19.ds AS metric_time__day
      , COUNT(DISTINCT sma_28009_cte.__bookers) AS __bookers
    FROM ***************************.mf_time_spine subq_19
    INNER JOIN (
      -- Read From CTE For node_id=sma_28009
      -- Select: ['metric_time__day']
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
        subq_21.metric_time__day > DATEADD(day, -2, subq_19.ds)
      )
    INNER JOIN
      sma_28009_cte
    ON
      subq_21.metric_time__day = sma_28009_cte.metric_time__day
    GROUP BY
      subq_19.ds
  ) subq_25
  ON
    DATEADD(day, -2, time_spine_src_28006.ds) = subq_25.metric_time__day
) subq_32
