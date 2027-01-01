test_name: test_nested_offsets_with_custom_grain
test_filename: test_custom_granularity.py
docstring:
  Check that a query for a nested offset metric does not select `metric_time` at different grains if not requested.

  It should not have `metric_time__day` in the output query.
sql_engine: DuckDB
---
WITH mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
)

, mf_time_spine_rows_2 AS (
  SELECT
    metric_time__day
  FROM mf_time_spine_rows
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_with_mf_time_spine AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , fct_bookings_rows.__bookings AS __bookings
  FROM mf_time_spine_rows
  INNER JOIN
    fct_bookings_rows
  ON
    mf_time_spine_rows.metric_time__day - INTERVAL 5 day = fct_bookings_rows.metric_time__day
)

SELECT
  mf_time_spine.alien_day AS metric_time__alien_day
  , 2 * (2 * SUM(fct_bookings_with_mf_time_spine.__bookings)) AS bookings_offset_twice
FROM mf_time_spine_rows_2
INNER JOIN
  fct_bookings_with_mf_time_spine
ON
  mf_time_spine_rows_2.metric_time__day - INTERVAL 2 day = fct_bookings_with_mf_time_spine.metric_time__day
LEFT OUTER JOIN
  ***************************.mf_time_spine
ON
  mf_time_spine_rows_2.metric_time__day = mf_time_spine.ds
GROUP BY
  mf_time_spine.alien_day
