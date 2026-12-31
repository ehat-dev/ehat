test_name: test_offset_metric_with_query_time_filters
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimizer behavior for a query against a derived offset metric.

  TODO: support metric time filters
sql_engine: Postgres
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH am_2_cte AS (
  -- Constrain Output with WHERE
  -- Select: ['__bookings', 'listing__country_latest', 'metric_time__day']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    metric_time__day
    , listing__country_latest
    , SUM(bookings) AS __bookings
  FROM (
    -- Join Standard Outputs
    -- Select: ['__bookings', 'listing__country_latest', 'booking__is_instant', 'metric_time__day']
    SELECT
      subq_31.metric_time__day AS metric_time__day
      , subq_31.booking__is_instant AS booking__is_instant
      , listings_latest_src_28000.country AS listing__country_latest
      , subq_31.__bookings AS bookings
    FROM (
      -- Read Elements From Semantic Model 'bookings_source'
      -- Metric Time Dimension 'ds'
      SELECT
        DATE_TRUNC('day', ds) AS metric_time__day
        , listing_id AS listing
        , is_instant AS booking__is_instant
        , 1 AS __bookings
      FROM ***************************.fct_bookings bookings_source_src_28000
    ) subq_31
    LEFT OUTER JOIN
      ***************************.dim_listings_latest listings_latest_src_28000
    ON
      subq_31.listing = listings_latest_src_28000.listing_id
  ) subq_36
  WHERE booking__is_instant
  GROUP BY
    metric_time__day
    , listing__country_latest
)

SELECT
  metric_time__day AS metric_time__day
  , listing__country_latest AS listing__country_latest
  , bookings - bookings_2_weeks_ago AS bookings_growth_2_weeks
FROM (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(am_2_cte.metric_time__day, subq_47.metric_time__day) AS metric_time__day
    , COALESCE(am_2_cte.listing__country_latest, subq_47.listing__country_latest) AS listing__country_latest
    , MAX(am_2_cte.__bookings) AS bookings
    , MAX(subq_47.bookings_2_weeks_ago) AS bookings_2_weeks_ago
  FROM am_2_cte
  FULL OUTER JOIN (
    -- Join to Time Spine Dataset
    -- Compute Metrics via Expressions
    SELECT
      time_spine_src_28006.ds AS metric_time__day
      , am_2_cte.listing__country_latest AS listing__country_latest
      , am_2_cte.__bookings AS bookings_2_weeks_ago
    FROM ***************************.mf_time_spine time_spine_src_28006
    INNER JOIN
      am_2_cte
    ON
      time_spine_src_28006.ds - MAKE_INTERVAL(days => 14) = am_2_cte.metric_time__day
  ) subq_47
  ON
    (
      am_2_cte.listing__country_latest = subq_47.listing__country_latest
    ) AND (
      am_2_cte.metric_time__day = subq_47.metric_time__day
    )
  GROUP BY
    COALESCE(am_2_cte.metric_time__day, subq_47.metric_time__day)
    , COALESCE(am_2_cte.listing__country_latest, subq_47.listing__country_latest)
) subq_48
