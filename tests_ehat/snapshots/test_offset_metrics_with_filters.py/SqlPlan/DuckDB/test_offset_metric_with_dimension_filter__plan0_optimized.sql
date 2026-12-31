test_name: test_offset_metric_with_dimension_filter
test_filename: test_offset_metrics_with_filters.py
sql_engine: DuckDB
expectation_description:
  The dimension filter should stay on the metric input before the offset join so
  it constrains the source rows that are being shifted.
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
    mf_time_spine.ds AS metric_time__day
    , bookings_by_day.__bookings AS bookings
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookings_by_day
  ON
    mf_time_spine.ds - INTERVAL 5 day = bookings_by_day.metric_time__day
)

SELECT
  metric_time__day
  , 2 * bookings AS bookings_offset_once
FROM bookings_by_day_2
