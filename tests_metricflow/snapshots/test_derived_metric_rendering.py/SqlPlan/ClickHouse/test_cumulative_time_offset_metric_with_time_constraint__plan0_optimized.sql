test_name: test_cumulative_time_offset_metric_with_time_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
SELECT
  metric_time__day
  , every_2_days_bookers_2_days_ago AS every_2_days_bookers_2_days_ago
FROM (
  SELECT
    subq_36.metric_time__day AS metric_time__day
    , subq_31.__bookers AS every_2_days_bookers_2_days_ago
  FROM (
    SELECT
      ds AS metric_time__day
    FROM ***************************.mf_time_spine time_spine_src_28006
    WHERE ds BETWEEN '2019-12-19' AND '2020-01-02'
  ) subq_36
  INNER JOIN (
    SELECT
      subq_26.metric_time__day AS metric_time__day
      , COUNT(DISTINCT subq_25.__bookers) AS __bookers
    FROM (
      SELECT
        ds AS metric_time__day
      FROM ***************************.mf_time_spine subq_27
      WHERE ds BETWEEN '2019-12-17' AND '2020-01-02'
    ) subq_26
    INNER JOIN (
      SELECT
        toStartOfDay(ds) AS metric_time__day
        , guest_id AS __bookers
      FROM ***************************.fct_bookings bookings_source_src_28000
      WHERE toStartOfDay(ds) BETWEEN '2019-12-15' AND '2020-01-02'
    ) subq_25
    ON
      (
        subq_25.metric_time__day <= subq_26.metric_time__day
      ) AND (
        subq_25.metric_time__day > addDays(subq_26.metric_time__day, -2)
      )
    GROUP BY
      subq_26.metric_time__day
  ) subq_31
  ON
    addDays(subq_36.metric_time__day, -2) = subq_31.metric_time__day
  WHERE subq_36.metric_time__day BETWEEN '2019-12-19' AND '2020-01-02'
) subq_40
SETTINGS join_use_nulls = 1
