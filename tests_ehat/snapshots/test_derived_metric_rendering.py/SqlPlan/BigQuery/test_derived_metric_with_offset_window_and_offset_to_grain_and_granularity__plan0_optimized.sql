test_name: test_derived_metric_with_offset_window_and_offset_to_grain_and_granularity
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH sma_28009_cte AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings bookings_source_src_28000
)

, pfe_9_cte AS (
  -- Read From Time Spine 'mf_time_spine'
  -- Change Column Aliases
  -- Select: ['metric_time__day', 'metric_time__year']
  -- Select: ['metric_time__day', 'metric_time__year']
  SELECT
    ds AS metric_time__day
    , TIMESTAMP_TRUNC(ds, year) AS metric_time__year
  FROM ***************************.mf_time_spine time_spine_src_28006
)

SELECT
  metric_time__year AS metric_time__year
  , month_start_bookings - bookings_1_month_ago AS bookings_month_start_compared_to_1_month_prior
FROM (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(subq_40.metric_time__year, subq_47.metric_time__year) AS metric_time__year
    , MAX(subq_40.month_start_bookings) AS month_start_bookings
    , MAX(subq_47.bookings_1_month_ago) AS bookings_1_month_ago
  FROM (
    -- Join to Time Spine Dataset
    -- Select: ['__bookings', 'metric_time__year']
    -- Select: ['__bookings', 'metric_time__year']
    -- Aggregate Inputs for Simple Metrics
    -- Compute Metrics via Expressions
    SELECT
      pfe_9_cte.metric_time__year AS metric_time__year
      , SUM(sma_28009_cte.__bookings) AS month_start_bookings
    FROM pfe_9_cte
    INNER JOIN
      sma_28009_cte
    ON
      TIMESTAMP_TRUNC(pfe_9_cte.metric_time__day, month) = sma_28009_cte.metric_time__day
    WHERE pfe_9_cte.metric_time__year = pfe_9_cte.metric_time__day
    GROUP BY
      metric_time__year
  ) subq_40
  FULL OUTER JOIN (
    -- Join to Time Spine Dataset
    -- Select: ['__bookings', 'metric_time__year']
    -- Select: ['__bookings', 'metric_time__year']
    -- Aggregate Inputs for Simple Metrics
    -- Compute Metrics via Expressions
    SELECT
      pfe_9_cte.metric_time__year AS metric_time__year
      , SUM(sma_28009_cte.__bookings) AS bookings_1_month_ago
    FROM pfe_9_cte
    INNER JOIN
      sma_28009_cte
    ON
      pfe_9_cte.metric_time__day = (DATE_ADD(CAST(sma_28009_cte.metric_time__day AS DATETIME), INTERVAL 1 month))
    GROUP BY
      metric_time__year
  ) subq_47
  ON
    subq_40.metric_time__year = subq_47.metric_time__year
  GROUP BY
    metric_time__year
) subq_48
