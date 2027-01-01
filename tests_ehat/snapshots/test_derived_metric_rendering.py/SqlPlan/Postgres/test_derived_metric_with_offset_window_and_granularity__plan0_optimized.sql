test_name: test_derived_metric_with_offset_window_and_granularity
test_filename: test_derived_metric_rendering.py
sql_engine: Postgres
---
WITH bookings_by_quarter AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('quarter', ds) AS metric_time__quarter
    , SUM(1) AS bookings
  FROM ***************************.fct_bookings
  GROUP BY
    DATE_TRUNC('quarter', ds)
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_2_weeks_ago_by_quarter AS (
  -- Join to Time Spine Dataset
  SELECT
    DATE_TRUNC('quarter', mf_time_spine.ds) AS metric_time__quarter
    , SUM(fct_bookings_rows.__bookings) AS bookings_2_weeks_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    fct_bookings_rows
  ON
    mf_time_spine.ds - MAKE_INTERVAL(days => 14) = fct_bookings_rows.metric_time__day
  GROUP BY
    DATE_TRUNC('quarter', mf_time_spine.ds)
)

, bookings_and_more_by_quarter AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(bookings_by_quarter.metric_time__quarter, bookings_2_weeks_ago_by_quarter.metric_time__quarter) AS metric_time__quarter
    , MAX(bookings_by_quarter.bookings) AS bookings
    , MAX(bookings_2_weeks_ago_by_quarter.bookings_2_weeks_ago) AS bookings_2_weeks_ago
  FROM bookings_by_quarter
  FULL OUTER JOIN
    bookings_2_weeks_ago_by_quarter
  ON
    bookings_by_quarter.metric_time__quarter = bookings_2_weeks_ago_by_quarter.metric_time__quarter
  GROUP BY
    COALESCE(bookings_by_quarter.metric_time__quarter, bookings_2_weeks_ago_by_quarter.metric_time__quarter)
)

SELECT
  metric_time__quarter
  , bookings - bookings_2_weeks_ago AS bookings_growth_2_weeks
FROM bookings_and_more_by_quarter
