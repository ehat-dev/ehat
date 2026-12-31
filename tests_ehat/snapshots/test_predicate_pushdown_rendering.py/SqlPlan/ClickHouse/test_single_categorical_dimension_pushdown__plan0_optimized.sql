test_name: test_single_categorical_dimension_pushdown
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests rendering a query where we expect predicate pushdown for a single categorical dimension.
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    listing_id AS listing
    , is_instant AS booking__is_instant
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_with_dim_listings_latest AS (
  SELECT
    fct_bookings_rows.booking__is_instant AS booking__is_instant
    , dim_listings_latest.country AS listing__country_latest
    , fct_bookings_rows.__bookings AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_rows.listing = dim_listings_latest.listing_id
)

, filtered_fct_bookings AS (
  SELECT
    bookings AS __bookings
    , listing__country_latest
  FROM fct_bookings_with_dim_listings_latest
  WHERE booking__is_instant
)

SELECT
  listing__country_latest
  , SUM(__bookings) AS bookings
FROM filtered_fct_bookings
GROUP BY
  listing__country_latest
SETTINGS join_use_nulls = 1
