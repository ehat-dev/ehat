test_name: test_saved_query_with_metric_joins_and_filter
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests rendering a query where we join to a time spine and query the filter input.

  This should produce a SQL query that applies the filter outside of the time spine join.
sql_engine: Redshift
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH pfe_6_cte AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  -- Select: ['capacity_latest', 'is_lux_latest', 'listing']
  SELECT
    listing_id AS listing
    , is_lux AS is_lux_latest
    , capacity AS capacity_latest
  FROM ***************************.dim_listings_latest listings_latest_src_28000
)

SELECT
  listing__capacity_latest AS listing__capacity_latest
  , bookings AS bookings
  , views AS views
  , CAST(bookings AS DOUBLE PRECISION) / CAST(NULLIF(views, 0) AS DOUBLE PRECISION) AS bookings_per_view
FROM (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(subq_41.listing__capacity_latest, subq_50.listing__capacity_latest) AS listing__capacity_latest
    , MAX(subq_41.bookings) AS bookings
    , MAX(subq_50.views) AS views
  FROM (
    -- Join Standard Outputs
    -- Select: ['__bookings', 'listing__capacity_latest', 'listing__is_lux_latest', 'metric_time__day']
    -- Constrain Output with WHERE
    -- Select: ['__bookings', 'listing__capacity_latest']
    -- Aggregate Inputs for Simple Metrics
    -- Compute Metrics via Expressions
    SELECT
      pfe_6_cte.capacity_latest AS listing__capacity_latest
      , SUM(subq_32.__bookings) AS bookings
    FROM (
      -- Read Elements From Semantic Model 'bookings_source'
      -- Metric Time Dimension 'ds'
      SELECT
        DATE_TRUNC('day', ds) AS metric_time__day
        , listing_id AS listing
        , 1 AS __bookings
      FROM ***************************.fct_bookings bookings_source_src_28000
    ) subq_32
    LEFT OUTER JOIN
      pfe_6_cte
    ON
      subq_32.listing = pfe_6_cte.listing
    WHERE (
      pfe_6_cte.is_lux_latest
    ) AND (
      subq_32.metric_time__day >= '2020-01-02'
    )
    GROUP BY
      pfe_6_cte.capacity_latest
  ) subq_41
  FULL OUTER JOIN (
    -- Join Standard Outputs
    -- Select: ['__views', 'listing__capacity_latest', 'listing__is_lux_latest', 'metric_time__day']
    -- Constrain Output with WHERE
    -- Select: ['__views', 'listing__capacity_latest']
    -- Aggregate Inputs for Simple Metrics
    -- Compute Metrics via Expressions
    SELECT
      pfe_6_cte.capacity_latest AS listing__capacity_latest
      , SUM(subq_43.__views) AS views
    FROM (
      -- Read Elements From Semantic Model 'views_source'
      -- Metric Time Dimension 'ds'
      SELECT
        DATE_TRUNC('day', ds) AS metric_time__day
        , listing_id AS listing
        , 1 AS __views
      FROM ***************************.fct_views views_source_src_28000
    ) subq_43
    LEFT OUTER JOIN
      pfe_6_cte
    ON
      subq_43.listing = pfe_6_cte.listing
    WHERE (
      pfe_6_cte.is_lux_latest
    ) AND (
      subq_43.metric_time__day >= '2020-01-02'
    )
    GROUP BY
      pfe_6_cte.capacity_latest
  ) subq_50
  ON
    subq_41.listing__capacity_latest = subq_50.listing__capacity_latest
  GROUP BY
    COALESCE(subq_41.listing__capacity_latest, subq_50.listing__capacity_latest)
) subq_51
