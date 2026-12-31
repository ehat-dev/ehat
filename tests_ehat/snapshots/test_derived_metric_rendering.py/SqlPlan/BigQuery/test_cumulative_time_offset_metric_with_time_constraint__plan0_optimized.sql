test_name: test_cumulative_time_offset_metric_with_time_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH ctr_3_cte AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  -- Constrain Time Range to [2019-12-15T00:00:00, 2020-01-02T00:00:00]
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , guest_id AS __bookers
  FROM ***************************.fct_bookings bookings_source_src_28000
  WHERE TIMESTAMP_TRUNC(ds, day) BETWEEN '2019-12-15' AND '2020-01-02'
)

SELECT
  metric_time__day AS metric_time__day
  , every_2_days_bookers_2_days_ago AS every_2_days_bookers_2_days_ago
FROM (
  -- Join to Time Spine Dataset
  -- Constrain Time Range to [2019-12-19T00:00:00, 2020-01-02T00:00:00]
  -- Compute Metrics via Expressions
  -- Compute Metrics via Expressions
  SELECT
    subq_39.metric_time__day AS metric_time__day
    , subq_34.__bookers AS every_2_days_bookers_2_days_ago
  FROM (
    -- Read From Time Spine 'mf_time_spine'
    -- Change Column Aliases
    -- Select: ['metric_time__day']
    -- Constrain Time Range to [2019-12-19T00:00:00, 2020-01-02T00:00:00]
    -- Select: ['metric_time__day']
    SELECT
      ds AS metric_time__day
    FROM ***************************.mf_time_spine time_spine_src_28006
    WHERE ds BETWEEN '2019-12-19' AND '2020-01-02'
  ) subq_39
  INNER JOIN (
    -- Join Self Over Time Range
    -- Select: ['__bookers', 'metric_time__day']
    -- Select: ['__bookers', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      subq_27.metric_time__day AS metric_time__day
      , COUNT(DISTINCT ctr_3_cte.__bookers) AS __bookers
    FROM (
      -- Read From Time Spine 'mf_time_spine'
      SELECT
        ds AS metric_time__day
      FROM ***************************.mf_time_spine subq_28
      WHERE ds BETWEEN '2019-12-17' AND '2020-01-02'
    ) subq_27
    INNER JOIN (
      -- Read From CTE For node_id=ctr_3
      -- Select: ['metric_time__day']
      SELECT
        metric_time__day
      FROM ctr_3_cte
      GROUP BY
        metric_time__day
    ) subq_30
    ON
      (
        subq_30.metric_time__day <= subq_27.metric_time__day
      ) AND (
        subq_30.metric_time__day > DATE_SUB(CAST(subq_27.metric_time__day AS DATETIME), INTERVAL 2 day)
      )
    INNER JOIN
      ctr_3_cte
    ON
      subq_30.metric_time__day = ctr_3_cte.metric_time__day
    GROUP BY
      metric_time__day
  ) subq_34
  ON
    DATE_SUB(CAST(subq_39.metric_time__day AS DATETIME), INTERVAL 2 day) = subq_34.metric_time__day
  WHERE subq_39.metric_time__day BETWEEN '2019-12-19' AND '2020-01-02'
) subq_43
