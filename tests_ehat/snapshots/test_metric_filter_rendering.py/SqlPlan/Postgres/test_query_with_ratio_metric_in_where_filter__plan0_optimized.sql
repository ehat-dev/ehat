test_name: test_query_with_ratio_metric_in_where_filter
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a query with a ratio metric in the query-level where filter.
sql_engine: Postgres
---
-- Join Standard Outputs
-- Select: ['__listings', 'listing__bookings_per_booker']
-- Constrain Output with WHERE
-- Select: ['__listings']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  SUM(subq_45.__listings) AS listings
FROM (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , 1 AS __listings
  FROM ***************************.dim_listings_latest listings_latest_src_28000
) subq_45
LEFT OUTER JOIN (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  -- Select: ['__bookings', '__bookers', 'listing']
  -- Select: ['__bookings', '__bookers', 'listing']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    listing_id AS listing
    , SUM(1) AS bookings
    , COUNT(DISTINCT guest_id) AS bookers
  FROM ***************************.fct_bookings bookings_source_src_28000
  GROUP BY
    listing_id
) subq_51
ON
  subq_45.listing = subq_51.listing
WHERE (CAST(subq_51.bookings AS DOUBLE PRECISION) / CAST(NULLIF(subq_51.bookers, 0) AS DOUBLE PRECISION)) > 1
