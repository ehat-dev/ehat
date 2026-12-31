test_name: test_cumulative_metric_with_query_time_filters
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimizer behavior for a query against a cumulative metric.

  TODO: support metric time filters
sql_engine: ClickHouse
---
WITH wcc_3_cte AS (
  SELECT
    bookers AS __bookers
    , listing__country_latest
    , metric_time__day
  FROM (
    SELECT
      toStartOfDay(bookings_source_src_28000.ds) AS metric_time__day
      , bookings_source_src_28000.is_instant AS booking__is_instant
      , listings_latest_src_28000.country AS listing__country_latest
      , bookings_source_src_28000.guest_id AS bookers
    FROM ***************************.fct_bookings bookings_source_src_28000
    LEFT OUTER JOIN
      ***************************.dim_listings_latest listings_latest_src_28000
    ON
      bookings_source_src_28000.listing_id = listings_latest_src_28000.listing_id
  ) subq_24
  WHERE booking__is_instant
)

SELECT
  subq_27.ds AS metric_time__day
  , wcc_3_cte.listing__country_latest AS listing__country_latest
  , COUNT(DISTINCT wcc_3_cte.__bookers) AS every_two_days_bookers
FROM ***************************.mf_time_spine subq_27
INNER JOIN (
  SELECT
    metric_time__day
  FROM wcc_3_cte
  GROUP BY
    metric_time__day
) subq_29
ON
  (
    subq_29.metric_time__day <= subq_27.ds
  ) AND (
    subq_29.metric_time__day > addDays(subq_27.ds, -2)
  )
INNER JOIN
  wcc_3_cte
ON
  subq_29.metric_time__day = wcc_3_cte.metric_time__day
GROUP BY
  subq_27.ds
  , wcc_3_cte.listing__country_latest
SETTINGS join_use_nulls = 1
