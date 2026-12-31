test_name: test_join_to_time_spine_with_filter_not_in_group_by_using_agg_time
test_filename: test_fill_nulls_with_rendering.py
sql_engine: BigQuery
---
WITH mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS booking__ds__day
    , ds AS metric_time__day
    , TIMESTAMP_TRUNC(ds, month) AS booking__ds__month
  FROM ***************************.mf_time_spine
)

, filtered_mf_time_spine AS (
  SELECT
    booking__ds__day
  FROM mf_time_spine_rows
  WHERE (
    metric_time__day >= '2020-01-02'
  ) AND (
    metric_time__day <= '2020-01-02'
  ) AND (
    booking__ds__month > '2020-01-01'
  )
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS booking__ds__day
    , TIMESTAMP_TRUNC(ds, month) AS booking__ds__month
    , TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , 1 AS bookings_join_to_time_spine_with_tiered_filters
  FROM ***************************.fct_bookings
)

, bookings_join_to_time_spine_with_tiered_filters_by_day AS (
  SELECT
    booking__ds__day
    , SUM(bookings_join_to_time_spine_with_tiered_filters) AS __bookings_join_to_time_spine_with_tiered_filters
  FROM fct_bookings_rows
  WHERE (
    metric_time__day >= '2020-01-02'
  ) AND (
    metric_time__day <= '2020-01-02'
  ) AND (
    booking__ds__month > '2020-01-01'
  )
  GROUP BY
    booking__ds__day
)

SELECT
  filtered_mf_time_spine.booking__ds__day AS booking__ds__day
  , bookings_join_to_time_spine_with_tiered_filters_by_day.__bookings_join_to_time_spine_with_tiered_filters AS bookings_join_to_time_spine_with_tiered_filters
FROM filtered_mf_time_spine
LEFT OUTER JOIN
  bookings_join_to_time_spine_with_tiered_filters_by_day
ON
  filtered_mf_time_spine.booking__ds__day = bookings_join_to_time_spine_with_tiered_filters_by_day.booking__ds__day
