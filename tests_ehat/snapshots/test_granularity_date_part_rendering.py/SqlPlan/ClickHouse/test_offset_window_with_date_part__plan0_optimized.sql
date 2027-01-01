test_name: test_offset_window_with_date_part
test_filename: test_granularity_date_part_rendering.py
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , toDayOfWeek(ds, 0) AS metric_time__extract_dow
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_by_extract_dow AS (
  SELECT
    metric_time__extract_dow
    , SUM(__bookings) AS bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__extract_dow
)

, bookings_2_weeks_ago_by_extract_dow AS (
  SELECT
    toDayOfWeek(mf_time_spine.ds, 0) AS metric_time__extract_dow
    , SUM(fct_bookings_rows.__bookings) AS bookings_2_weeks_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    fct_bookings_rows
  ON
    addDays(mf_time_spine.ds, -14) = fct_bookings_rows.metric_time__day
  GROUP BY
    toDayOfWeek(mf_time_spine.ds, 0)
)

, bookings_and_more_by_extract_dow AS (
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
    COALESCE(bookings_by_extract_dow.metric_time__extract_dow, bookings_2_weeks_ago_by_extract_dow.metric_time__extract_dow)
)

SELECT
  metric_time__extract_dow
  , bookings - bookings_2_weeks_ago AS bookings_growth_2_weeks
FROM bookings_and_more_by_extract_dow
SETTINGS join_use_nulls = 1
