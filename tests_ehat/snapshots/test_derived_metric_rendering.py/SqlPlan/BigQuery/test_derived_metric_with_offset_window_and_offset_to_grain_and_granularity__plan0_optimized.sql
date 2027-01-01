test_name: test_derived_metric_with_offset_window_and_offset_to_grain_and_granularity
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
    , TIMESTAMP_TRUNC(ds, year) AS metric_time__year
  FROM ***************************.mf_time_spine
)

, month_start_bookings_by_year AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__year AS metric_time__year
    , SUM(fct_bookings_rows.__bookings) AS month_start_bookings
  FROM mf_time_spine_rows
  INNER JOIN
    fct_bookings_rows
  ON
    TIMESTAMP_TRUNC(mf_time_spine_rows.metric_time__day, month) = fct_bookings_rows.metric_time__day
  WHERE mf_time_spine_rows.metric_time__year = mf_time_spine_rows.metric_time__day
  GROUP BY
    metric_time__year
)

, bookings_1_month_ago_by_year AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__year AS metric_time__year
    , SUM(fct_bookings_rows.__bookings) AS bookings_1_month_ago
  FROM mf_time_spine_rows
  INNER JOIN
    fct_bookings_rows
  ON
    mf_time_spine_rows.metric_time__day = (DATE_ADD(CAST(fct_bookings_rows.metric_time__day AS DATETIME), INTERVAL 1 month))
  GROUP BY
    metric_time__year
)

, month_start_bookings_and_more_by_year AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(month_start_bookings_by_year.metric_time__year, bookings_1_month_ago_by_year.metric_time__year) AS metric_time__year
    , MAX(month_start_bookings_by_year.month_start_bookings) AS month_start_bookings
    , MAX(bookings_1_month_ago_by_year.bookings_1_month_ago) AS bookings_1_month_ago
  FROM month_start_bookings_by_year
  FULL OUTER JOIN
    bookings_1_month_ago_by_year
  ON
    month_start_bookings_by_year.metric_time__year = bookings_1_month_ago_by_year.metric_time__year
  GROUP BY
    metric_time__year
)

SELECT
  metric_time__year
  , month_start_bookings - bookings_1_month_ago AS bookings_month_start_compared_to_1_month_prior
FROM month_start_bookings_and_more_by_year
