test_name: test_query_with_derived_metric_in_where_filter
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a query with a derived metric in the query-level where filter.
sql_engine: ClickHouse
---
SELECT
  SUM(subq_46.__listings) AS listings
FROM (
  SELECT
    listing_id AS listing
    , 1 AS __listings
  FROM ***************************.dim_listings_latest listings_latest_src_28000
) subq_46
LEFT OUTER JOIN (
  SELECT
    listing
    , booking_value * views AS listing__views_times_booking_value
  FROM (
    SELECT
      COALESCE(subq_52.listing, subq_58.listing) AS listing
      , MAX(subq_52.booking_value) AS booking_value
      , MAX(subq_58.views) AS views
    FROM (
      SELECT
        listing_id AS listing
        , SUM(booking_value) AS booking_value
      FROM ***************************.fct_bookings bookings_source_src_28000
      GROUP BY
        listing_id
    ) subq_52
    FULL OUTER JOIN (
      SELECT
        listing_id AS listing
        , SUM(1) AS views
      FROM ***************************.fct_views views_source_src_28000
      GROUP BY
        listing_id
    ) subq_58
    ON
      subq_52.listing = subq_58.listing
    GROUP BY
      COALESCE(subq_52.listing, subq_58.listing)
  ) subq_59
) subq_61
ON
  subq_46.listing = subq_61.listing
WHERE subq_61.listing__views_times_booking_value > 1
SETTINGS join_use_nulls = 1
