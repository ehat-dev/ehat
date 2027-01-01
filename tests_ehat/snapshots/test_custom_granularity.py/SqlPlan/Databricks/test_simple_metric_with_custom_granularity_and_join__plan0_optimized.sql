test_name: test_simple_metric_with_custom_granularity_and_join
test_filename: test_custom_granularity.py
sql_engine: Databricks
---
-- Join to Custom Granularity Dataset
SELECT
  mf_time_spine.alien_day AS listing__ds__alien_day
  , SUM(fct_bookings_rows.__bookings) AS bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
) fct_bookings_rows
LEFT OUTER JOIN
  ***************************.dim_listings_latest
ON
  fct_bookings_rows.listing = dim_listings_latest.listing_id
LEFT OUTER JOIN
  ***************************.mf_time_spine
ON
  DATE_TRUNC('day', dim_listings_latest.created_at) = mf_time_spine.ds
GROUP BY
  mf_time_spine.alien_day
