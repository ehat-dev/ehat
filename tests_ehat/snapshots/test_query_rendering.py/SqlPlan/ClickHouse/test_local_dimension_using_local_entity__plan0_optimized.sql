test_name: test_local_dimension_using_local_entity
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
SELECT
  country AS listing__country_latest
  , SUM(1) AS listings
FROM ***************************.dim_listings_latest
GROUP BY
  country
SETTINGS join_use_nulls = 1
