test_name: test_derived_fill_nulls_for_one_input_metric
test_filename: test_fill_nulls_with_rendering.py
sql_engine: Postgres
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
    , 1 AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
)

, mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
)

, bookings_fill_nulls_with_0_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings_fill_nulls_with_0) AS __bookings_fill_nulls_with_0
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, bookings_fill_nulls_with_0_by_day_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_fill_nulls_with_0_by_day.__bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
  FROM mf_time_spine_rows
  LEFT OUTER JOIN
    bookings_fill_nulls_with_0_by_day
  ON
    mf_time_spine_rows.metric_time__day = bookings_fill_nulls_with_0_by_day.metric_time__day
)

, bookings_fill_nulls_with_0_by_day_3 AS (
  SELECT
    metric_time__day
    , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
  FROM bookings_fill_nulls_with_0_by_day_2
)

, bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings) AS __bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, bookings_2_weeks_ago_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_by_day.__bookings AS bookings_2_weeks_ago
  FROM mf_time_spine_rows
  INNER JOIN
    bookings_by_day
  ON
    mf_time_spine_rows.metric_time__day - MAKE_INTERVAL(days => 14) = bookings_by_day.metric_time__day
)

, bookings_fill_nulls_with_0_and_more_by_day AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(bookings_fill_nulls_with_0_by_day_3.metric_time__day, bookings_2_weeks_ago_by_day.metric_time__day) AS metric_time__day
    , COALESCE(MAX(bookings_fill_nulls_with_0_by_day_3.bookings_fill_nulls_with_0), 0) AS bookings_fill_nulls_with_0
    , MAX(bookings_2_weeks_ago_by_day.bookings_2_weeks_ago) AS bookings_2_weeks_ago
  FROM bookings_fill_nulls_with_0_by_day_3
  FULL OUTER JOIN
    bookings_2_weeks_ago_by_day
  ON
    bookings_fill_nulls_with_0_by_day_3.metric_time__day = bookings_2_weeks_ago_by_day.metric_time__day
  GROUP BY
    COALESCE(bookings_fill_nulls_with_0_by_day_3.metric_time__day, bookings_2_weeks_ago_by_day.metric_time__day)
)

SELECT
  metric_time__day
  , bookings_fill_nulls_with_0 - bookings_2_weeks_ago AS bookings_growth_2_weeks_fill_nulls_with_0_for_non_offset
FROM bookings_fill_nulls_with_0_and_more_by_day
