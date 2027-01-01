test_name: test_no_metrics_with_custom_granularity_in_filter_and_group_by
test_filename: test_custom_granularity.py
docstring:
  Group by items only queried with a filter on a custom grain, where that grain is also used in the group by.
sql_engine: ClickHouse
---
WITH dim_listings_latest_with_mf_time_spine AS (
  SELECT
    mf_time_spine.alien_day AS listing__ds__alien_day
  FROM ***************************.dim_listings_latest
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    toStartOfDay(dim_listings_latest.created_at) = mf_time_spine.ds
)

, filtered_dim_listings_latest AS (
  SELECT
    listing__ds__alien_day
  FROM dim_listings_latest_with_mf_time_spine
  WHERE listing__ds__alien_day = '2020-01-01'
)

SELECT
  listing__ds__alien_day
FROM filtered_dim_listings_latest
GROUP BY
  listing__ds__alien_day
SETTINGS join_use_nulls = 1
