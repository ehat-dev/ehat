test_name: test_nested_offsets_with_time_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH pfe_8_cte AS (
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine time_spine_src_28006
)

SELECT
  metric_time__day AS metric_time__day
  , 2 * bookings_offset_once AS bookings_offset_twice
FROM (
  SELECT
    subq_35.metric_time__day AS metric_time__day
    , subq_32.bookings_offset_once AS bookings_offset_once
  FROM (
    SELECT
      metric_time__day
    FROM pfe_8_cte
    WHERE metric_time__day BETWEEN '2020-01-12' AND '2020-01-13'
  ) subq_35
  INNER JOIN (
    SELECT
      metric_time__day
      , 2 * bookings AS bookings_offset_once
    FROM (
      SELECT
        pfe_8_cte.metric_time__day AS metric_time__day
        , subq_25.__bookings AS bookings
      FROM pfe_8_cte
      INNER JOIN (
        SELECT
          metric_time__day
          , SUM(__bookings) AS __bookings
        FROM (
          SELECT
            toStartOfDay(ds) AS metric_time__day
            , 1 AS __bookings
          FROM ***************************.fct_bookings bookings_source_src_28000
        ) subq_24
        GROUP BY
          metric_time__day
      ) subq_25
      ON
        addDays(pfe_8_cte.metric_time__day, -5) = subq_25.metric_time__day
    ) subq_31
  ) subq_32
  ON
    addDays(subq_35.metric_time__day, -2) = subq_32.metric_time__day
) subq_36
SETTINGS join_use_nulls = 1
