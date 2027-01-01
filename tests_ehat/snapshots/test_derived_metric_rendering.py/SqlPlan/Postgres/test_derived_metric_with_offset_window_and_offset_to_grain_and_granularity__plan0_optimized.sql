test_name: test_derived_metric_with_offset_window_and_offset_to_grain_and_granularity
test_filename: test_derived_metric_rendering.py
sql_engine: Postgres
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, month_start_bookings_by_year AS (
  -- Join to Time Spine Dataset
  SELECT
    DATE_TRUNC('year', mf_time_spine.ds) AS metric_time__year
    , SUM(fct_bookings_rows.__bookings) AS month_start_bookings
  FROM ***************************.mf_time_spine
  INNER JOIN
    fct_bookings_rows
  ON
    DATE_TRUNC('month', mf_time_spine.ds) = fct_bookings_rows.metric_time__day
  WHERE DATE_TRUNC('year', mf_time_spine.ds) = mf_time_spine.ds
  GROUP BY
    DATE_TRUNC('year', mf_time_spine.ds)
)

, fct_bookings_rows_2 AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_1_month_ago_by_year AS (
  -- Join to Time Spine Dataset
  SELECT
    DATE_TRUNC('year', mf_time_spine.ds) AS metric_time__year
    , SUM(fct_bookings_rows_2.__bookings) AS bookings_1_month_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    fct_bookings_rows_2
  ON
    mf_time_spine.ds = (fct_bookings_rows_2.metric_time__day + MAKE_INTERVAL(months => CAST (1 AS INTEGER)))
  GROUP BY
    DATE_TRUNC('year', mf_time_spine.ds)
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
    COALESCE(month_start_bookings_by_year.metric_time__year, bookings_1_month_ago_by_year.metric_time__year)
)

SELECT
  metric_time__year
  , month_start_bookings - bookings_1_month_ago AS bookings_month_start_compared_to_1_month_prior
FROM month_start_bookings_and_more_by_year
