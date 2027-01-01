test_name: test_multi_join_node
test_filename: test_dataflow_to_sql_plan.py
docstring:
  Tests converting a dataflow plan to a SQL query plan where there is a join between 1 simple-metric input and 2 dimensions.
sql_engine: DuckDB
---
WITH dim_listings_latest_rows AS (
  -- Read Elements From Semantic Model 'listings_latest'
  SELECT
    listing_id AS listing
    , country AS country_latest
  FROM ***************************.dim_listings_latest
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  SELECT
    listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, dim_listings_latest_rows_2 AS (
  SELECT
    listing
    , country_latest
  FROM dim_listings_latest_rows
)

, dim_listings_latest_rows_3 AS (
  SELECT
    listing
  FROM dim_listings_latest_rows
)

SELECT
  dim_listings_latest_rows_2.country_latest AS listing__country_latest
  , fct_bookings_rows.listing AS listing
  , fct_bookings_rows.__bookings AS __bookings
FROM fct_bookings_rows
LEFT OUTER JOIN
  dim_listings_latest_rows_2
ON
  fct_bookings_rows.listing = dim_listings_latest_rows_2.listing
LEFT OUTER JOIN
  dim_listings_latest_rows_3
ON
  fct_bookings_rows.listing = dim_listings_latest_rows_3.listing
