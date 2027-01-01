test_name: test_no_metric_custom_granularity_joined_to_non_default_grain
test_filename: test_custom_granularity.py
sql_engine: Databricks
---
-- Join to Custom Granularity Dataset
SELECT
  mf_time_spine_3.alien_day AS user__bio_added_ts__alien_day
  , mf_time_spine_2.alien_day AS metric_time__alien_day
  , DATE_TRUNC('month', dim_users.bio_added_ts) AS user__bio_added_ts__month
  , mf_time_spine.ds AS metric_time__day
FROM ***************************.dim_users
CROSS JOIN
  ***************************.mf_time_spine
LEFT OUTER JOIN
  ***************************.mf_time_spine mf_time_spine_2
ON
  mf_time_spine.ds = mf_time_spine_2.ds
LEFT OUTER JOIN
  ***************************.mf_time_spine mf_time_spine_3
ON
  DATE_TRUNC('day', dim_users.bio_added_ts) = mf_time_spine_3.ds
GROUP BY
  mf_time_spine_3.alien_day
  , mf_time_spine_2.alien_day
  , DATE_TRUNC('month', dim_users.bio_added_ts)
  , mf_time_spine.ds
