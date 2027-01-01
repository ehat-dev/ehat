test_name: test_cumulative_fill_nulls
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
WITH sma_28009_cte AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , guest_id AS __bookers_fill_nulls_with_0_join_to_timespine
  FROM ***************************.fct_bookings bookings_source_src_28000
)

SELECT
  metric_time__day AS metric_time__day
  , COALESCE(__bookers_fill_nulls_with_0_join_to_timespine, 0) AS every_two_days_bookers_fill_nulls_with_0
FROM (
  SELECT
    time_spine_src_28006.ds AS metric_time__day
    , subq_24.__bookers_fill_nulls_with_0_join_to_timespine AS __bookers_fill_nulls_with_0_join_to_timespine
  FROM ***************************.mf_time_spine time_spine_src_28006
  LEFT OUTER JOIN (
    SELECT
      subq_18.ds AS metric_time__day
      , COUNT(DISTINCT sma_28009_cte.__bookers_fill_nulls_with_0_join_to_timespine) AS __bookers_fill_nulls_with_0_join_to_timespine
    FROM ***************************.mf_time_spine subq_18
    INNER JOIN (
      SELECT
        metric_time__day
      FROM sma_28009_cte
      GROUP BY
        metric_time__day
    ) subq_20
    ON
      (
        subq_20.metric_time__day <= subq_18.ds
      ) AND (
        subq_20.metric_time__day > addDays(subq_18.ds, -2)
      )
    INNER JOIN
      sma_28009_cte
    ON
      subq_20.metric_time__day = sma_28009_cte.metric_time__day
    GROUP BY
      subq_18.ds
  ) subq_24
  ON
    time_spine_src_28006.ds = subq_24.metric_time__day
) subq_29
SETTINGS join_use_nulls = 1
