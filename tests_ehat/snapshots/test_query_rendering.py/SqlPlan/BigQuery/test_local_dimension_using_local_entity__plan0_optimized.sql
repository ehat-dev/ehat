test_name: test_local_dimension_using_local_entity
test_filename: test_query_rendering.py
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'listings_latest'
-- Metric Time Dimension 'ds'
-- Select: ['__listings', 'listing__country_latest']
-- Select: ['__listings', 'listing__country_latest']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  country AS listing__country_latest
  , SUM(1) AS listings
FROM ***************************.dim_listings_latest listings_latest_src_28000
GROUP BY
  listing__country_latest
