test_name: test_no_metrics_with_custom_granularity_in_filter_and_group_by
test_filename: test_custom_granularity.py
docstring:
  Group by items only queried with a filter on a custom grain, where that grain is also used in the group by.
sql_engine: BigQuery
---
SELECT
  listing__ds__alien_day
FROM (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Join to Custom Granularity Dataset
  SELECT
    mf_time_spine.alien_day AS listing__ds__alien_day
  FROM ***************************.dim_listings_latest
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    TIMESTAMP_TRUNC(dim_listings_latest.created_at, day) = mf_time_spine.ds
) dim_listings_latest_with_mf_time_spine
WHERE listing__ds__alien_day = '2020-01-01'
GROUP BY
  listing__ds__alien_day
