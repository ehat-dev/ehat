test_name: test_offset_to_grain_with_agg_time_dim
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH am_2_cte AS (
  SELECT
    booking__ds__day
    , SUM(__bookings) AS __bookings
  FROM (
    SELECT
      toStartOfDay(ds) AS booking__ds__day
      , 1 AS __bookings
    FROM ***************************.fct_bookings bookings_source_src_28000
  ) subq_21
  GROUP BY
    booking__ds__day
)

SELECT
  booking__ds__day AS booking__ds__day
  , bookings - bookings_at_start_of_month AS bookings_growth_since_start_of_month
FROM (
  SELECT
    COALESCE(am_2_cte.booking__ds__day, subq_30.booking__ds__day) AS booking__ds__day
    , MAX(am_2_cte.__bookings) AS bookings
    , MAX(subq_30.bookings_at_start_of_month) AS bookings_at_start_of_month
  FROM am_2_cte
  FULL OUTER JOIN (
    SELECT
      time_spine_src_28006.ds AS booking__ds__day
      , am_2_cte.__bookings AS bookings_at_start_of_month
    FROM ***************************.mf_time_spine time_spine_src_28006
    INNER JOIN
      am_2_cte
    ON
      toStartOfMonth(time_spine_src_28006.ds) = am_2_cte.booking__ds__day
  ) subq_30
  ON
    am_2_cte.booking__ds__day = subq_30.booking__ds__day
  GROUP BY
    COALESCE(am_2_cte.booking__ds__day, subq_30.booking__ds__day)
) subq_31
SETTINGS join_use_nulls = 1
