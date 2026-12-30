test_name: test_cumulative_time_offset_metric_with_time_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: Trino
---
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  metric_time__day
  , every_2_days_bookers_2_days_ago AS every_2_days_bookers_2_days_ago
FROM (
  -- Join to Time Spine Dataset
  -- Constrain Time Range to [2019-12-19T00:00:00, 2020-01-02T00:00:00]
  -- Compute Metrics via Expressions
  -- Compute Metrics via Expressions
  SELECT
    subq_36.metric_time__day AS metric_time__day
    , subq_31.__bookers AS every_2_days_bookers_2_days_ago
  FROM (
    -- Read From Time Spine 'mf_time_spine'
    -- Change Column Aliases
    -- Select: ['metric_time__day']
    -- Constrain Time Range to [2019-12-19T00:00:00, 2020-01-02T00:00:00]
    -- Select: ['metric_time__day']
    SELECT
      ds AS metric_time__day
    FROM ***************************.mf_time_spine time_spine_src_28006
    WHERE ds BETWEEN timestamp '2019-12-19' AND timestamp '2020-01-02'
  ) subq_36
  INNER JOIN (
    -- Join Self Over Time Range
    -- Select: ['__bookers', 'metric_time__day']
    -- Select: ['__bookers', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      subq_26.metric_time__day AS metric_time__day
      , COUNT(DISTINCT subq_25.__bookers) AS __bookers
    FROM (
      -- Read From Time Spine 'mf_time_spine'
      SELECT
        ds AS metric_time__day
      FROM ***************************.mf_time_spine subq_27
      WHERE ds BETWEEN timestamp '2019-12-17' AND timestamp '2020-01-02'
    ) subq_26
    INNER JOIN (
      -- Read Elements From Semantic Model 'bookings_source'
      -- Metric Time Dimension 'ds'
      -- Constrain Time Range to [2019-12-15T00:00:00, 2020-01-02T00:00:00]
      SELECT
        DATE_TRUNC('day', ds) AS metric_time__day
        , guest_id AS __bookers
      FROM ***************************.fct_bookings bookings_source_src_28000
      WHERE DATE_TRUNC('day', ds) BETWEEN timestamp '2019-12-15' AND timestamp '2020-01-02'
    ) subq_25
    ON
      (
        subq_25.metric_time__day <= subq_26.metric_time__day
      ) AND (
        subq_25.metric_time__day > DATE_ADD('day', -2, subq_26.metric_time__day)
      )
    GROUP BY
      subq_26.metric_time__day
  ) subq_31
  ON
    DATE_ADD('day', -2, subq_36.metric_time__day) = subq_31.metric_time__day
  WHERE subq_36.metric_time__day BETWEEN timestamp '2019-12-19' AND timestamp '2020-01-02'
) subq_40
