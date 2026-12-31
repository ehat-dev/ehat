test_name: test_cumulative_metric_with_query_time_filters
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimizer behavior for a query against a cumulative metric.

  TODO: support metric time filters
sql_engine: ClickHouse
---
WITH fct_bookings_with_mf_time_spine AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , fct_bookings.listing_id AS listing
    , fct_bookings.is_instant AS booking__is_instant
    , fct_bookings.guest_id AS __bookers
  FROM ***************************.mf_time_spine
  INNER JOIN
    ***************************.fct_bookings
  ON
    (
      toStartOfDay(fct_bookings.ds) <= mf_time_spine.ds
    ) AND (
      toStartOfDay(fct_bookings.ds) > addDays(mf_time_spine.ds, -2)
    )
)

, fct_bookings_with_dim_listings_latest AS (
  SELECT
    fct_bookings_with_mf_time_spine.metric_time__day AS metric_time__day
    , fct_bookings_with_mf_time_spine.booking__is_instant AS booking__is_instant
    , dim_listings_latest.country AS listing__country_latest
    , fct_bookings_with_mf_time_spine.__bookers AS bookers
  FROM fct_bookings_with_mf_time_spine
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_with_mf_time_spine.listing = dim_listings_latest.listing_id
)

, filtered_fct_bookings AS (
  SELECT
    bookers AS __bookers
    , listing__country_latest
    , metric_time__day
  FROM fct_bookings_with_dim_listings_latest
  WHERE booking__is_instant
)

SELECT
  metric_time__day
  , listing__country_latest
  , COUNT(DISTINCT __bookers) AS every_two_days_bookers
FROM filtered_fct_bookings
GROUP BY
  metric_time__day
  , listing__country_latest
SETTINGS join_use_nulls = 1
