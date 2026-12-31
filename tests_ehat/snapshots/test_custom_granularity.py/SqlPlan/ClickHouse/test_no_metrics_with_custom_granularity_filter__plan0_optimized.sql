test_name: test_no_metrics_with_custom_granularity_filter
test_filename: test_custom_granularity.py
docstring:
  Group by items only queried with a filter on a custom grain, where that grain is not used in the group by.
sql_engine: ClickHouse
---
SELECT
  toStartOfDay(listings_latest_src_28000.created_at) AS listing__ds__day
FROM ***************************.dim_listings_latest listings_latest_src_28000
LEFT OUTER JOIN
  ***************************.mf_time_spine subq_5
ON
  toStartOfDay(listings_latest_src_28000.created_at) = subq_5.ds
WHERE subq_5.alien_day = '2020-01-01'
GROUP BY
  toStartOfDay(listings_latest_src_28000.created_at)
SETTINGS join_use_nulls = 1
