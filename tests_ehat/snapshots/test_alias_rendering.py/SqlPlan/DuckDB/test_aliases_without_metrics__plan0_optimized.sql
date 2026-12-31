test_name: test_aliases_without_metrics
test_filename: test_alias_rendering.py
docstring:
  Tests a plan with an aliased dimension.
sql_engine: DuckDB
---
-- Read Elements From Semantic Model 'listings_latest'
-- Select: ['listing__capacity_latest', 'listing']
-- Constrain Output with WHERE
-- Select: ['listing__capacity_latest', 'listing']
-- Order By ['listing__capacity_latest', 'listing']
-- Change Column Aliases
-- Write to DataTable
SELECT
  listing_id
  , capacity AS listing_capacity
FROM ***************************.dim_listings_latest listings_latest_src_28000
WHERE capacity > 2
GROUP BY
  listing_id
  , capacity
ORDER BY listing_capacity, listing_id
