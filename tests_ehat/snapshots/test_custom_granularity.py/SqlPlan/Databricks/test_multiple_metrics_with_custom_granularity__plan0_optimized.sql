test_name: test_multiple_metrics_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: Databricks
---
-- Combine Aggregated Outputs
-- Write to DataTable
SELECT
  COALESCE(subq_23.metric_time__alien_day, subq_30.metric_time__alien_day) AS metric_time__alien_day
  , MAX(subq_23.bookings) AS bookings
  , MAX(subq_30.listings) AS listings
FROM (
  -- Metric Time Dimension 'ds'
  -- Join to Custom Granularity Dataset
  -- Select: ['__bookings', 'metric_time__alien_day']
  -- Select: ['__bookings', 'metric_time__alien_day']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    subq_18.alien_day AS metric_time__alien_day
    , SUM(subq_17.__bookings) AS bookings
  FROM (
    -- Read Elements From Semantic Model 'bookings_source'
    SELECT
      1 AS __bookings
      , DATE_TRUNC('day', ds) AS ds__day
    FROM ***************************.fct_bookings bookings_source_src_28000
  ) subq_17
  LEFT OUTER JOIN
    ***************************.mf_time_spine subq_18
  ON
    subq_17.ds__day = subq_18.ds
  GROUP BY
    subq_18.alien_day
) subq_23
FULL OUTER JOIN (
  -- Metric Time Dimension 'ds'
  -- Join to Custom Granularity Dataset
  -- Select: ['__listings', 'metric_time__alien_day']
  -- Select: ['__listings', 'metric_time__alien_day']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    subq_25.alien_day AS metric_time__alien_day
    , SUM(subq_24.__listings) AS listings
  FROM (
    -- Read Elements From Semantic Model 'listings_latest'
    SELECT
      1 AS __listings
      , DATE_TRUNC('day', created_at) AS ds__day
    FROM ***************************.dim_listings_latest listings_latest_src_28000
  ) subq_24
  LEFT OUTER JOIN
    ***************************.mf_time_spine subq_25
  ON
    subq_24.ds__day = subq_25.ds
  GROUP BY
    subq_25.alien_day
) subq_30
ON
  subq_23.metric_time__alien_day = subq_30.metric_time__alien_day
GROUP BY
  COALESCE(subq_23.metric_time__alien_day, subq_30.metric_time__alien_day)
