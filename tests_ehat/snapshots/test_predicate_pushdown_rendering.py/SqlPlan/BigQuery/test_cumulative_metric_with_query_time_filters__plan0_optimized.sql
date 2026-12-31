test_name: test_cumulative_metric_with_query_time_filters
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimizer behavior for a query against a cumulative metric.

  TODO: support metric time filters
sql_engine: BigQuery
---
WITH fct_bookings_with_mf_time_spine AS (
  -- Join Self Over Time Range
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
      TIMESTAMP_TRUNC(fct_bookings.ds, day) <= mf_time_spine.ds
    ) AND (
      TIMESTAMP_TRUNC(fct_bookings.ds, day) > DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 2 day)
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

SELECT
  metric_time__day
  , listing__country_latest
  , COUNT(DISTINCT bookers) AS every_two_days_bookers
FROM fct_bookings_with_dim_listings_latest
WHERE booking__is_instant
GROUP BY
  metric_time__day
  , listing__country_latest
