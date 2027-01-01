test_name: test_window_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative window metric queried with non-default grains.

  Uses both metric_time and agg_time_dimension. Excludes default grain.
sql_engine: ClickHouse
---
WITH sma_28009_cte AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , guest_id AS __bookers_fill_nulls_with_0_join_to_timespine
  FROM ***************************.fct_bookings bookings_source_src_28000
)

SELECT
  metric_time__week AS metric_time__week
  , booking__ds__month AS booking__ds__month
  , every_two_days_bookers_fill_nulls_with_0 AS every_two_days_bookers_fill_nulls_with_0
FROM (
  SELECT
    metric_time__week
    , booking__ds__month
    , FIRST_VALUE(COALESCE(__bookers_fill_nulls_with_0_join_to_timespine, 0)) OVER (
      PARTITION BY
        metric_time__week
        , booking__ds__month
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS every_two_days_bookers_fill_nulls_with_0
  FROM (
    SELECT
      time_spine_src_28006.ds AS metric_time__day
      , toStartOfWeek(time_spine_src_28006.ds, 1) AS metric_time__week
      , toStartOfMonth(time_spine_src_28006.ds) AS booking__ds__month
      , subq_26.__bookers_fill_nulls_with_0_join_to_timespine AS __bookers_fill_nulls_with_0_join_to_timespine
    FROM ***************************.mf_time_spine time_spine_src_28006
    LEFT OUTER JOIN (
      SELECT
        toStartOfMonth(subq_20.ds) AS booking__ds__month
        , subq_20.ds AS metric_time__day
        , toStartOfWeek(subq_20.ds, 1) AS metric_time__week
        , COUNT(DISTINCT sma_28009_cte.__bookers_fill_nulls_with_0_join_to_timespine) AS __bookers_fill_nulls_with_0_join_to_timespine
      FROM ***************************.mf_time_spine subq_20
      INNER JOIN (
        SELECT
          metric_time__day
        FROM sma_28009_cte
        GROUP BY
          metric_time__day
      ) subq_22
      ON
        (
          subq_22.metric_time__day <= subq_20.ds
        ) AND (
          subq_22.metric_time__day > addDays(subq_20.ds, -2)
        )
      INNER JOIN
        sma_28009_cte
      ON
        subq_22.metric_time__day = sma_28009_cte.metric_time__day
      GROUP BY
        toStartOfMonth(subq_20.ds)
        , subq_20.ds
        , toStartOfWeek(subq_20.ds, 1)
    ) subq_26
    ON
      (
        toStartOfWeek(time_spine_src_28006.ds, 1) = subq_26.metric_time__week
      ) AND (
        toStartOfMonth(time_spine_src_28006.ds) = subq_26.booking__ds__month
      ) AND (
        time_spine_src_28006.ds = subq_26.metric_time__day
      )
  ) subq_31
) subq_34
GROUP BY
  metric_time__week
  , booking__ds__month
  , every_two_days_bookers_fill_nulls_with_0
SETTINGS join_use_nulls = 1
