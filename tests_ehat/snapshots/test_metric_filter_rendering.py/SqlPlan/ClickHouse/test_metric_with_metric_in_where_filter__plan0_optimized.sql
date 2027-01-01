test_name: test_metric_with_metric_in_where_filter
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a query with a metric in the metric-level where filter.
sql_engine: ClickHouse
---
SELECT
  subq_24.metric_time__day AS metric_time__day
  , SUM(subq_24.__active_listings) AS active_listings
FROM (
  SELECT
    toStartOfDay(created_at) AS metric_time__day
    , listing_id AS listing
    , 1 AS __active_listings
  FROM ***************************.dim_listings_latest listings_latest_src_28000
) subq_24
LEFT OUTER JOIN (
  SELECT
    listing_id AS listing
    , SUM(1) AS listing__bookings
  FROM ***************************.fct_bookings bookings_source_src_28000
  GROUP BY
    listing_id
) subq_31
ON
  subq_24.listing = subq_31.listing
WHERE subq_31.listing__bookings > 2
GROUP BY
  subq_24.metric_time__day
SETTINGS join_use_nulls = 1
