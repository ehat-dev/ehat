test_name: test_distinct_values
test_filename: test_query_rendering.py
docstring:
  Tests a plan to get distinct values for a dimension.
sql_engine: ClickHouse
---
WITH dim_listings_latest_rows AS (
  SELECT
    country AS listing__country_latest
  FROM ***************************.dim_listings_latest
)

, filtered_dim_listings_latest AS (
  SELECT
    listing__country_latest
  FROM dim_listings_latest_rows
  WHERE listing__country_latest = 'us'
)

SELECT
  listing__country_latest
FROM filtered_dim_listings_latest
GROUP BY
  listing__country_latest
ORDER BY listing__country_latest DESC
LIMIT 100
SETTINGS join_use_nulls = 1
