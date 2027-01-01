test_name: test_distinct_values_query_with_metric_filter
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a distinct values query with a metric in the query-level where filter.
sql_engine: Databricks
---
-- Join Standard Outputs
-- Select: ['listing', 'listing__bookings']
-- Constrain Output with WHERE
-- Select: ['listing']
-- Write to DataTable
SELECT
  lux_listing_mapping_src_28000.listing_id AS listing
FROM ***************************.dim_lux_listing_id_mapping lux_listing_mapping_src_28000
FULL OUTER JOIN (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  -- Select: ['__bookings', 'listing']
  -- Select: ['__bookings', 'listing']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  -- Select: ['listing', 'listing__bookings']
  SELECT
    listing_id AS listing
    , SUM(1) AS listing__bookings
  FROM ***************************.fct_bookings bookings_source_src_28000
  GROUP BY
    listing_id
) subq_27
ON
  lux_listing_mapping_src_28000.listing_id = subq_27.listing
WHERE subq_27.listing__bookings > 2
GROUP BY
  lux_listing_mapping_src_28000.listing_id
