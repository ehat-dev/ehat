test_name: test_metric_custom_granularity_joined_to_non_default_grain
test_filename: test_custom_granularity.py
sql_engine: Databricks
---
-- Metric Time Dimension 'ds'
-- Join to Custom Granularity Dataset
SELECT
  mf_time_spine.alien_day AS metric_time__alien_day
  , dim_listings_latest_rows.listing__ds__month AS listing__ds__month
  , SUM(dim_listings_latest_rows.__listings) AS listings
FROM (
  -- Read Elements From Semantic Model 'listings_latest'
  SELECT
    1 AS __listings
    , DATE_TRUNC('day', created_at) AS ds__day
    , DATE_TRUNC('month', created_at) AS listing__ds__month
  FROM ***************************.dim_listings_latest
) dim_listings_latest_rows
LEFT OUTER JOIN
  ***************************.mf_time_spine
ON
  dim_listings_latest_rows.ds__day = mf_time_spine.ds
GROUP BY
  mf_time_spine.alien_day
  , dim_listings_latest_rows.listing__ds__month
