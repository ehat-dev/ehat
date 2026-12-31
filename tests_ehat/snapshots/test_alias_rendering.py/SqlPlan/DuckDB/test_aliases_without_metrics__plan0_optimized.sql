test_name: test_aliases_without_metrics
test_filename: test_alias_rendering.py
docstring:
  Tests a plan with an aliased dimension.
sql_engine: DuckDB
---
SELECT
  listing AS listing_id
  , listing__capacity_latest AS listing_capacity
FROM (
  -- Read Elements From Semantic Model 'listings_latest'
  SELECT
    listing_id AS listing
    , capacity AS listing__capacity_latest
  FROM ***************************.dim_listings_latest
) dim_listings_latest_rows
WHERE listing__capacity_latest > 2
GROUP BY
  listing
  , listing__capacity_latest
ORDER BY listing_capacity, listing_id
