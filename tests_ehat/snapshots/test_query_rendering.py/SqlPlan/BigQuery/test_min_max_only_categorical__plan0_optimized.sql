test_name: test_min_max_only_categorical
test_filename: test_query_rendering.py
docstring:
  Tests a min max only query with a categorical dimension.
sql_engine: BigQuery
---
-- Calculate min and max
SELECT
  MIN(listing__country_latest) AS listing__country_latest__min
  , MAX(listing__country_latest) AS listing__country_latest__max
FROM (
  -- Read Elements From Semantic Model 'listings_latest'
  SELECT
    country AS listing__country_latest
  FROM ***************************.dim_listings_latest
  GROUP BY
    listing__country_latest
) distinct_country_latest
