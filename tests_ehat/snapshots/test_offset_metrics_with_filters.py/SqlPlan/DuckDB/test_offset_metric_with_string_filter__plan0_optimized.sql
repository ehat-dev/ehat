test_name: test_offset_metric_with_string_filter
test_filename: test_offset_metrics_with_filters.py
sql_engine: DuckDB
expectation_description:
  This test uses TRUE as a placeholder for arbitrary opaque SQL. Opaque SQL
  predicates are not analyzed for safe splitting and are assumed not to reference
  aggregation time dimensions. The current expectation is that the filter should
  be pushed to the pre-aggregation branch. However, the appropriate behavior may
  be to not push at all.
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS bookings
  FROM ***************************.fct_bookings
)

, bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(bookings) AS __bookings
  FROM fct_bookings_rows
  WHERE TRUE
  GROUP BY
    metric_time__day
)

, bookings_by_day_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookings_by_day.__bookings AS bookings
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookings_by_day
  ON
    mf_time_spine.ds - INTERVAL 5 day = bookings_by_day.metric_time__day
)

SELECT
  metric_time__day
  , 2 * bookings AS bookings_offset_once
FROM bookings_by_day_2
