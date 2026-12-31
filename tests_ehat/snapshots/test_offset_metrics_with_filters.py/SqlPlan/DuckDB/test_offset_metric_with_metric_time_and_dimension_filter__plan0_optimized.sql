test_name: test_offset_metric_with_metric_time_and_dimension_filter
test_filename: test_offset_metrics_with_filters.py
sql_engine: DuckDB
expectation_description:
  The combined predicate should run after the offset join and before aggregation,
  when both the output date and country are available.
---
WITH fct_bookings_rows AS (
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
    dim_listings_latest.country AS listing__country_latest
    , fct_bookings_rows.metric_time__day AS metric_time__day
    , fct_bookings_rows.__bookings AS __bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_rows.listing = dim_listings_latest.listing_id
)

, fct_bookings_with_mf_time_spine AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , fct_bookings_with_dim_listings_latest.listing__country_latest AS listing__country_latest
    , fct_bookings_with_dim_listings_latest.__bookings AS bookings
  FROM ***************************.mf_time_spine
  INNER JOIN
    fct_bookings_with_dim_listings_latest
  ON
    mf_time_spine.ds - INTERVAL 5 day = fct_bookings_with_dim_listings_latest.metric_time__day
)

, bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(bookings) AS bookings
  FROM fct_bookings_with_mf_time_spine
  WHERE metric_time__day = '2020-01-01' AND listing__country_latest == 'us'
  GROUP BY
    metric_time__day
)

SELECT
  metric_time__day
  , 2 * bookings AS bookings_offset_once
FROM bookings_by_day
