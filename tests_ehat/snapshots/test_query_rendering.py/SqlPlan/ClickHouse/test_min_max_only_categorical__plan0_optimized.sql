test_name: test_min_max_only_categorical
test_filename: test_query_rendering.py
docstring:
  Tests a min max only query with a categorical dimension.
sql_engine: ClickHouse
---
SELECT
  CASE WHEN COUNT(*) > 0 THEN MIN(listing__country_latest) END AS listing__country_latest__min
  , CASE WHEN COUNT(*) > 0 THEN MAX(listing__country_latest) END AS listing__country_latest__max
FROM (
  SELECT
    country AS listing__country_latest
  FROM ***************************.dim_listings_latest
  GROUP BY country
) distinct_country_latest
SETTINGS join_use_nulls = 1
