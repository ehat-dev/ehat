test_name: test_window_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative window metric queried with non-default grains.

  Uses both metric_time and agg_time_dimension. Excludes default grain.
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , guest_id AS __bookers_fill_nulls_with_0_join_to_timespine
  FROM ***************************.fct_bookings
)

, distinct_day AS (
  SELECT
    metric_time__day
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, bookers_fill_nulls_with_0_join_to_timespine_by_month_and_m AS (
  -- Join Self Over Time Range
  SELECT
    TIMESTAMP_TRUNC(mf_time_spine.ds, month) AS booking__ds__month
    , mf_time_spine.ds AS metric_time__day
    , TIMESTAMP_TRUNC(mf_time_spine.ds, isoweek) AS metric_time__week
    , COUNT(DISTINCT fct_bookings_rows.__bookers_fill_nulls_with_0_join_to_timespine) AS __bookers_fill_nulls_with_0_join_to_timespine
  FROM ***************************.mf_time_spine
  INNER JOIN
    distinct_day
  ON
    (
      distinct_day.metric_time__day <= mf_time_spine.ds
    ) AND (
      distinct_day.metric_time__day > DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 2 day)
    )
  INNER JOIN
    fct_bookings_rows
  ON
    distinct_day.metric_time__day = fct_bookings_rows.metric_time__day
  GROUP BY
    booking__ds__month
    , metric_time__day
    , metric_time__week
)

, bookers_fill_nulls_with_0_join_to_timespine_by_day_and_mor AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , TIMESTAMP_TRUNC(mf_time_spine.ds, isoweek) AS metric_time__week
    , TIMESTAMP_TRUNC(mf_time_spine.ds, month) AS booking__ds__month
    , bookers_fill_nulls_with_0_join_to_timespine_by_month_and_m.__bookers_fill_nulls_with_0_join_to_timespine AS __bookers_fill_nulls_with_0_join_to_timespine
  FROM ***************************.mf_time_spine
  LEFT OUTER JOIN
    bookers_fill_nulls_with_0_join_to_timespine_by_month_and_m
  ON
    (
      TIMESTAMP_TRUNC(mf_time_spine.ds, isoweek) = bookers_fill_nulls_with_0_join_to_timespine_by_month_and_m.metric_time__week
    ) AND (
      TIMESTAMP_TRUNC(mf_time_spine.ds, month) = bookers_fill_nulls_with_0_join_to_timespine_by_month_and_m.booking__ds__month
    ) AND (
      mf_time_spine.ds = bookers_fill_nulls_with_0_join_to_timespine_by_month_and_m.metric_time__day
    )
)

, every_two_days_bookers_fill_nulls_with_0_by_week_and_more AS (
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__week
    , booking__ds__month
    , FIRST_VALUE(COALESCE(__bookers_fill_nulls_with_0_join_to_timespine, 0)) OVER (
      PARTITION BY
        metric_time__week
        , booking__ds__month
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS every_two_days_bookers_fill_nulls_with_0
  FROM bookers_fill_nulls_with_0_join_to_timespine_by_day_and_mor
)

SELECT
  metric_time__week
  , booking__ds__month
  , every_two_days_bookers_fill_nulls_with_0
FROM every_two_days_bookers_fill_nulls_with_0_by_week_and_more
GROUP BY
  metric_time__week
  , booking__ds__month
  , every_two_days_bookers_fill_nulls_with_0
