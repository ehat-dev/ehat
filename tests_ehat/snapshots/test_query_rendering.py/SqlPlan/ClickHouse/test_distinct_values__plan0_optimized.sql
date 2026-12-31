test_name: test_distinct_values
test_filename: test_query_rendering.py
docstring:
  Tests a plan to get distinct values for a dimension.
sql_engine: ClickHouse
---
SELECT
  country AS listing__country_latest
FROM ***************************.dim_listings_latest listings_latest_src_28000
WHERE country = 'us'
GROUP BY
  country
ORDER BY listing__country_latest DESC
LIMIT 100
SETTINGS join_use_nulls = 1
