test_name: test_multiple_time_spines_in_query_for_join_to_time_spine_metric
test_filename: test_custom_granularity.py
sql_engine: Databricks
---
WITH mf_time_spine_with_mf_time_spine_hour AS (
  -- Join to Custom Granularity Dataset
  SELECT
    mf_time_spine.alien_day AS metric_time__alien_day
    , mf_time_spine_hour.ts AS metric_time__hour
  FROM ***************************.mf_time_spine_hour
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    DATE_TRUNC('day', mf_time_spine_hour.ts) = mf_time_spine.ds
)

, dim_users_rows AS (
  -- Read Elements From Semantic Model 'users_ds_source'
  SELECT
    1 AS __subdaily_join_to_time_spine_metric
    , DATE_TRUNC('hour', archived_at) AS archived_at__hour
    , DATE_TRUNC('day', archived_at) AS archived_at__day
  FROM ***************************.dim_users
)

, subdaily_join_to_time_spine_metric_by_alien_day_and_more AS (
  -- Metric Time Dimension 'archived_at'
  -- Join to Custom Granularity Dataset
  SELECT
    mf_time_spine.alien_day AS metric_time__alien_day
    , dim_users_rows.archived_at__hour AS metric_time__hour
    , SUM(dim_users_rows.__subdaily_join_to_time_spine_metric) AS __subdaily_join_to_time_spine_metric
  FROM dim_users_rows
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    dim_users_rows.archived_at__day = mf_time_spine.ds
  GROUP BY
    mf_time_spine.alien_day
    , dim_users_rows.archived_at__hour
)

SELECT
  mf_time_spine_with_mf_time_spine_hour.metric_time__alien_day AS metric_time__alien_day
  , mf_time_spine_with_mf_time_spine_hour.metric_time__hour AS metric_time__hour
  , subdaily_join_to_time_spine_metric_by_alien_day_and_more.__subdaily_join_to_time_spine_metric AS subdaily_join_to_time_spine_metric
FROM mf_time_spine_with_mf_time_spine_hour
LEFT OUTER JOIN
  subdaily_join_to_time_spine_metric_by_alien_day_and_more
ON
  (
    (
      mf_time_spine_with_mf_time_spine_hour.metric_time__alien_day = subdaily_join_to_time_spine_metric_by_alien_day_and_more.metric_time__alien_day
    ) OR (
      (
        mf_time_spine_with_mf_time_spine_hour.metric_time__alien_day IS NULL
      ) AND (
        subdaily_join_to_time_spine_metric_by_alien_day_and_more.metric_time__alien_day IS NULL
      )
    )
  ) AND (
    mf_time_spine_with_mf_time_spine_hour.metric_time__hour = subdaily_join_to_time_spine_metric_by_alien_day_and_more.metric_time__hour
  )
