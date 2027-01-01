test_name: test_offset_window_with_date_part
test_filename: test_granularity_date_part_rendering.py
sql_engine: BigQuery
---
WITH bookings_by_extract_dow AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    IF(EXTRACT(dayofweek FROM ds) = 1, 7, EXTRACT(dayofweek FROM ds) - 1) AS metric_time__extract_dow
    , SUM(1) AS bookings
  FROM ***************************.fct_bookings
  GROUP BY
    metric_time__extract_dow
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_2_weeks_ago_by_extract_dow AS (
  -- Join to Time Spine Dataset
  SELECT
    IF(EXTRACT(dayofweek FROM mf_time_spine.ds) = 1, 7, EXTRACT(dayofweek FROM mf_time_spine.ds) - 1) AS metric_time__extract_dow
    , SUM(fct_bookings_rows.__bookings) AS bookings_2_weeks_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    fct_bookings_rows
  ON
    DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 14 day) = fct_bookings_rows.metric_time__day
  GROUP BY
    metric_time__extract_dow
)

, bookings_and_more_by_extract_dow AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(bookings_by_extract_dow.metric_time__extract_dow, bookings_2_weeks_ago_by_extract_dow.metric_time__extract_dow) AS metric_time__extract_dow
    , MAX(bookings_by_extract_dow.bookings) AS bookings
    , MAX(bookings_2_weeks_ago_by_extract_dow.bookings_2_weeks_ago) AS bookings_2_weeks_ago
  FROM bookings_by_extract_dow
  FULL OUTER JOIN
    bookings_2_weeks_ago_by_extract_dow
  ON
    bookings_by_extract_dow.metric_time__extract_dow = bookings_2_weeks_ago_by_extract_dow.metric_time__extract_dow
  GROUP BY
    metric_time__extract_dow
)

SELECT
  metric_time__extract_dow
  , bookings - bookings_2_weeks_ago AS bookings_growth_2_weeks
FROM bookings_and_more_by_extract_dow
