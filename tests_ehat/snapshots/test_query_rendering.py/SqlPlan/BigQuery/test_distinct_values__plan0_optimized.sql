test_name: test_distinct_values
test_filename: test_query_rendering.py
docstring:
  Tests a plan to get distinct values for a dimension.
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'listings_latest'
-- Select: ['listing__country_latest']
-- Constrain Output with WHERE
-- Select: ['listing__country_latest']
-- Order By ['listing__country_latest'] Limit 100
-- Write to DataTable
SELECT
  country AS listing__country_latest
FROM ***************************.dim_listings_latest listings_latest_src_28000
WHERE country = 'us'
GROUP BY
  listing__country_latest
ORDER BY listing__country_latest DESC
LIMIT 100
