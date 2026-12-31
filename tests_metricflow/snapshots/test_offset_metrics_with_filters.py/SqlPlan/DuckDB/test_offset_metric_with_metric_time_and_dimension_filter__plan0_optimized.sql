test_name: test_offset_metric_with_metric_time_and_dimension_filter
test_filename: test_offset_metrics_with_filters.py
sql_engine: DuckDB
expectation_description:
  The combined predicate should run after the offset join and before aggregation,
  when both the output date and country are available.
---
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  metric_time__day
  , 2 * bookings AS bookings_offset_once
FROM (
  -- Constrain Output with WHERE
  -- Select: ['__bookings', 'metric_time__day']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    metric_time__day
    , SUM(bookings) AS bookings
  FROM (
    -- Join to Time Spine Dataset
    -- Select: ['__bookings', 'listing__country_latest', 'metric_time__day']
    SELECT
      time_spine_src_28006.ds AS metric_time__day
      , subq_22.listing__country_latest AS listing__country_latest
      , subq_22.__bookings AS bookings
    FROM ***************************.mf_time_spine time_spine_src_28006
    INNER JOIN (
      -- Join Standard Outputs
      SELECT
        listings_latest_src_28000.country AS listing__country_latest
        , subq_18.metric_time__day AS metric_time__day
        , subq_18.__bookings AS __bookings
      FROM (
        -- Read Elements From Semantic Model 'bookings_source'
        -- Metric Time Dimension 'ds'
        SELECT
          DATE_TRUNC('day', ds) AS metric_time__day
          , listing_id AS listing
          , 1 AS __bookings
        FROM ***************************.fct_bookings bookings_source_src_28000
      ) subq_18
      LEFT OUTER JOIN
        ***************************.dim_listings_latest listings_latest_src_28000
      ON
        subq_18.listing = listings_latest_src_28000.listing_id
    ) subq_22
    ON
      time_spine_src_28006.ds - INTERVAL 5 day = subq_22.metric_time__day
  ) subq_28
  WHERE metric_time__day = '2020-01-01' AND listing__country_latest == 'us'
  GROUP BY
    metric_time__day
) subq_32
