test_name: test_saved_query_with_order_by_and_limit
test_filename: test_query_rendering.py
sql_engine: DuckDB
---
-- Combine Aggregated Outputs
-- Order By ['metric_time__day', 'listing__capacity_latest', 'bookings', 'views'] Limit 10
-- Write to DataTable
WITH pfe_6_cte AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  -- Select: ['capacity_latest', 'listing']
  SELECT
    listing_id AS listing
    , capacity AS capacity_latest
  FROM ***************************.dim_listings_latest listings_latest_src_28000
)

SELECT
  COALESCE(subq_35.metric_time__day, subq_43.metric_time__day) AS metric_time__day
  , COALESCE(subq_35.listing__capacity_latest, subq_43.listing__capacity_latest) AS listing__capacity_latest
  , MAX(subq_35.bookings) AS bookings
  , MAX(subq_43.views) AS views
FROM (
  -- Join Standard Outputs
  -- Select: ['__bookings', 'listing__capacity_latest', 'metric_time__day']
  -- Select: ['__bookings', 'listing__capacity_latest', 'metric_time__day']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    subq_27.metric_time__day AS metric_time__day
    , pfe_6_cte.capacity_latest AS listing__capacity_latest
    , SUM(subq_27.__bookings) AS bookings
  FROM (
    -- Read Elements From Semantic Model 'bookings_source'
    -- Metric Time Dimension 'ds'
    SELECT
      DATE_TRUNC('day', ds) AS metric_time__day
      , listing_id AS listing
      , 1 AS __bookings
    FROM ***************************.fct_bookings bookings_source_src_28000
  ) subq_27
  LEFT OUTER JOIN
    pfe_6_cte
  ON
    subq_27.listing = pfe_6_cte.listing
  GROUP BY
    subq_27.metric_time__day
    , pfe_6_cte.capacity_latest
) subq_35
FULL OUTER JOIN (
  -- Join Standard Outputs
  -- Select: ['__views', 'listing__capacity_latest', 'metric_time__day']
  -- Select: ['__views', 'listing__capacity_latest', 'metric_time__day']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  SELECT
    subq_37.metric_time__day AS metric_time__day
    , pfe_6_cte.capacity_latest AS listing__capacity_latest
    , SUM(subq_37.__views) AS views
  FROM (
    -- Read Elements From Semantic Model 'views_source'
    -- Metric Time Dimension 'ds'
    SELECT
      DATE_TRUNC('day', ds) AS metric_time__day
      , listing_id AS listing
      , 1 AS __views
    FROM ***************************.fct_views views_source_src_28000
  ) subq_37
  LEFT OUTER JOIN
    pfe_6_cte
  ON
    subq_37.listing = pfe_6_cte.listing
  GROUP BY
    subq_37.metric_time__day
    , pfe_6_cte.capacity_latest
) subq_43
ON
  (
    subq_35.listing__capacity_latest = subq_43.listing__capacity_latest
  ) AND (
    subq_35.metric_time__day = subq_43.metric_time__day
  )
GROUP BY
  COALESCE(subq_35.metric_time__day, subq_43.metric_time__day)
  , COALESCE(subq_35.listing__capacity_latest, subq_43.listing__capacity_latest)
ORDER BY metric_time__day DESC, listing__capacity_latest, bookings DESC, views
LIMIT 10
