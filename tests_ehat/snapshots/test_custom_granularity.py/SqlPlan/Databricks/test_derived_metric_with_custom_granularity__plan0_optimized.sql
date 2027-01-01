test_name: test_derived_metric_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: Databricks
---
SELECT
  booking__ds__alien_day
  , booking_value * 0.05 / bookers AS booking_fees_per_booker
FROM (
  -- Metric Time Dimension 'ds'
  -- Join to Custom Granularity Dataset
  SELECT
    mf_time_spine.alien_day AS booking__ds__alien_day
    , SUM(fct_bookings.booking_value) AS booking_value
    , COUNT(DISTINCT fct_bookings.guest_id) AS bookers
  FROM ***************************.fct_bookings
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    DATE_TRUNC('day', fct_bookings.ds) = mf_time_spine.ds
  GROUP BY
    mf_time_spine.alien_day
) fct_bookings_by_alien_day
