test_name: test_cumulative_metric_with_query_time_filters
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimizer behavior for a query against a cumulative metric.

  TODO: support metric time filters
sql_engine: ClickHouse
---
WITH fct_bookings_with_dim_listings_latest AS (
  SELECT
    fct_bookings.guest_id AS __bookers
    , dim_listings_latest.country AS listing__country_latest
    , toStartOfDay(fct_bookings.ds) AS metric_time__day
  FROM ***************************.fct_bookings
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings.listing_id = dim_listings_latest.listing_id
  WHERE fct_bookings.is_instant
)

, distinct_day AS (
  SELECT
    metric_time__day
  FROM fct_bookings_with_dim_listings_latest
  GROUP BY
    metric_time__day
)

SELECT
  mf_time_spine.ds AS metric_time__day
  , fct_bookings_with_dim_listings_latest.listing__country_latest AS listing__country_latest
  , COUNT(DISTINCT fct_bookings_with_dim_listings_latest.__bookers) AS every_two_days_bookers
FROM ***************************.mf_time_spine
INNER JOIN
  distinct_day
ON
  (
    distinct_day.metric_time__day <= mf_time_spine.ds
  ) AND (
    distinct_day.metric_time__day > addDays(mf_time_spine.ds, -2)
  )
INNER JOIN
  fct_bookings_with_dim_listings_latest
ON
  distinct_day.metric_time__day = fct_bookings_with_dim_listings_latest.metric_time__day
GROUP BY
  mf_time_spine.ds
  , fct_bookings_with_dim_listings_latest.listing__country_latest
SETTINGS join_use_nulls = 1
