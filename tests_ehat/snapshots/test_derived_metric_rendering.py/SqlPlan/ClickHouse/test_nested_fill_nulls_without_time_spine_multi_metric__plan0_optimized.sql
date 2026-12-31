test_name: test_nested_fill_nulls_without_time_spine_multi_metric
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
SELECT
  COALESCE(subq_22.metric_time__day, subq_28.metric_time__day) AS metric_time__day
  , MAX(subq_22.nested_fill_nulls_without_time_spine) AS nested_fill_nulls_without_time_spine
  , MAX(subq_28.listings) AS listings
FROM (
  SELECT
    metric_time__day
    , 3 * twice_bookings_fill_nulls_with_0_without_time_spine AS nested_fill_nulls_without_time_spine
  FROM (
    SELECT
      metric_time__day
      , 2 * bookings_fill_nulls_with_0_without_time_spine AS twice_bookings_fill_nulls_with_0_without_time_spine
    FROM (
      SELECT
        metric_time__day
        , COALESCE(__bookings_fill_nulls_with_0_without_time_spine, 0) AS bookings_fill_nulls_with_0_without_time_spine
      FROM (
        SELECT
          toStartOfDay(ds) AS metric_time__day
          , SUM(1) AS __bookings_fill_nulls_with_0_without_time_spine
        FROM ***************************.fct_bookings bookings_source_src_28000
        GROUP BY
          toStartOfDay(ds)
      ) subq_19
    ) subq_20
  ) subq_21
) subq_22
FULL OUTER JOIN (
  SELECT
    toStartOfDay(created_at) AS metric_time__day
    , SUM(1) AS listings
  FROM ***************************.dim_listings_latest listings_latest_src_28000
  GROUP BY
    toStartOfDay(created_at)
) subq_28
ON
  subq_22.metric_time__day = subq_28.metric_time__day
GROUP BY
  COALESCE(subq_22.metric_time__day, subq_28.metric_time__day)
SETTINGS join_use_nulls = 1
