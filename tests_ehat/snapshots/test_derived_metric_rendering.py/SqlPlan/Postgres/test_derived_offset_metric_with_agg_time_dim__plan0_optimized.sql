test_name: test_derived_offset_metric_with_agg_time_dim
test_filename: test_derived_metric_rendering.py
sql_engine: Postgres
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS booking__ds__day
    , booking_value AS __booking_value
    , guest_id AS __bookers
  FROM ***************************.fct_bookings
)

, booking_value_by_day AS (
  SELECT
    booking__ds__day
    , SUM(__booking_value) AS __booking_value
  FROM fct_bookings_rows
  GROUP BY
    booking__ds__day
)

, booking_value_by_day_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS booking__ds__day
    , booking_value_by_day.__booking_value AS booking_value
  FROM ***************************.mf_time_spine
  INNER JOIN
    booking_value_by_day
  ON
    mf_time_spine.ds - MAKE_INTERVAL(weeks => 1) = booking_value_by_day.booking__ds__day
)

, bookers_by_day AS (
  SELECT
    booking__ds__day
    , COUNT(DISTINCT __bookers) AS bookers
  FROM fct_bookings_rows
  GROUP BY
    booking__ds__day
)

, booking_value_and_bookers_by_day AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(booking_value_by_day_2.booking__ds__day, bookers_by_day.booking__ds__day) AS booking__ds__day
    , MAX(booking_value_by_day_2.booking_value) AS booking_value
    , MAX(bookers_by_day.bookers) AS bookers
  FROM booking_value_by_day_2
  FULL OUTER JOIN
    bookers_by_day
  ON
    booking_value_by_day_2.booking__ds__day = bookers_by_day.booking__ds__day
  GROUP BY
    COALESCE(booking_value_by_day_2.booking__ds__day, bookers_by_day.booking__ds__day)
)

SELECT
  booking__ds__day
  , booking_value * 0.05 / bookers AS booking_fees_last_week_per_booker_this_week
FROM booking_value_and_bookers_by_day
