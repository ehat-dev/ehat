test_name: test_offset_metric_with_separate_metric_time_and_dimension_filters
test_filename: test_offset_metrics_with_filters.py
docstring:
  Test querying a time-offset metric with separate filters that allow for different filter placement.
sql_engine: DuckDB
expectation_description:
  The metric_time portion of the filter (`{{ TimeDimension('metric_time', 'day')
  }} = '2020-01-01'`) should be applied on the time spine / output side of the
  offset join, ideally by pushing it to the time spine before the join, while the
  dimension portion (`{{ Dimension('listing__country_latest') }} == 'us'`) should
  stay on the pre-offset metric input.
---
WITH mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
)

, filtered_mf_time_spine AS (
  SELECT
    metric_time__day
  FROM mf_time_spine_rows
  WHERE metric_time__day = '2020-01-01'
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_with_dim_listings_latest AS (
  SELECT
    fct_bookings_rows.metric_time__day AS metric_time__day
    , dim_listings_latest.country AS listing__country_latest
    , fct_bookings_rows.__bookings AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_rows.listing = dim_listings_latest.listing_id
)

, bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(bookings) AS __bookings
  FROM fct_bookings_with_dim_listings_latest
  WHERE listing__country_latest == 'us'
  GROUP BY
    metric_time__day
)

, bookings_by_day_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    filtered_mf_time_spine.metric_time__day AS metric_time__day
    , bookings_by_day.__bookings AS bookings
  FROM filtered_mf_time_spine
  INNER JOIN
    bookings_by_day
  ON
    filtered_mf_time_spine.metric_time__day - INTERVAL 5 day = bookings_by_day.metric_time__day
)

SELECT
  metric_time__day
  , 2 * bookings AS bookings_offset_once
FROM bookings_by_day_2
