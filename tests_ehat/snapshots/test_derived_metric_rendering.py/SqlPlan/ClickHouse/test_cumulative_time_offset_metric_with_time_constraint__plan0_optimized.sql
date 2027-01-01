test_name: test_cumulative_time_offset_metric_with_time_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH ctr_3_cte AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , guest_id AS __bookers
  FROM ***************************.fct_bookings bookings_source_src_28000
  WHERE toStartOfDay(ds) BETWEEN '2019-12-15' AND '2020-01-02'
)

SELECT
  metric_time__day AS metric_time__day
  , every_2_days_bookers_2_days_ago AS every_2_days_bookers_2_days_ago
FROM (
  SELECT
    subq_39.metric_time__day AS metric_time__day
    , subq_34.__bookers AS every_2_days_bookers_2_days_ago
  FROM (
    SELECT
      ds AS metric_time__day
    FROM ***************************.mf_time_spine time_spine_src_28006
    WHERE ds BETWEEN '2019-12-19' AND '2020-01-02'
  ) subq_39
  INNER JOIN (
    SELECT
      subq_27.metric_time__day AS metric_time__day
      , COUNT(DISTINCT ctr_3_cte.__bookers) AS __bookers
    FROM (
      SELECT
        ds AS metric_time__day
      FROM ***************************.mf_time_spine subq_28
      WHERE ds BETWEEN '2019-12-17' AND '2020-01-02'
    ) subq_27
    INNER JOIN (
      SELECT
        metric_time__day
      FROM ctr_3_cte
      GROUP BY
        metric_time__day
    ) subq_30
    ON
      (
        subq_30.metric_time__day <= subq_27.metric_time__day
      ) AND (
        subq_30.metric_time__day > addDays(subq_27.metric_time__day, -2)
      )
    INNER JOIN
      ctr_3_cte
    ON
      subq_30.metric_time__day = ctr_3_cte.metric_time__day
    GROUP BY
      subq_27.metric_time__day
  ) subq_34
  ON
    addDays(subq_39.metric_time__day, -2) = subq_34.metric_time__day
  WHERE subq_39.metric_time__day BETWEEN '2019-12-19' AND '2020-01-02'
) subq_43
SETTINGS join_use_nulls = 1
