test_name: test_nested_derived_metric_offset_with_joined_where_constraint_not_selected
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH pfe_9_cte AS (
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine time_spine_src_28006
)

SELECT
  metric_time__day AS metric_time__day
  , 2 * bookings_offset_once AS bookings_offset_twice
FROM (
  SELECT
    pfe_9_cte.metric_time__day AS metric_time__day
    , subq_31.bookings_offset_once AS bookings_offset_once
  FROM pfe_9_cte
  INNER JOIN (
    SELECT
      metric_time__day
      , 2 * bookings AS bookings_offset_once
    FROM (
      SELECT
        pfe_9_cte.metric_time__day AS metric_time__day
        , subq_24.__bookings AS bookings
      FROM pfe_9_cte
      INNER JOIN (
        SELECT
          toStartOfDay(ds) AS metric_time__day
          , SUM(1) AS __bookings
        FROM ***************************.fct_bookings bookings_source_src_28000
        WHERE is_instant
        GROUP BY
          toStartOfDay(ds)
      ) subq_24
      ON
        addDays(pfe_9_cte.metric_time__day, -5) = subq_24.metric_time__day
    ) subq_30
  ) subq_31
  ON
    addDays(pfe_9_cte.metric_time__day, -2) = subq_31.metric_time__day
) subq_33
SETTINGS join_use_nulls = 1
