test_name: test_compute_metrics_node_ratio_from_multiple_semantic_models
test_filename: test_dataflow_to_sql_plan.py
docstring:
  Tests the combine metrics node for ratio type metrics.
sql_engine: DuckDB
---
WITH dim_listings_latest_rows AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , country AS country_latest
  FROM ***************************.dim_listings_latest
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS ds__day
    , listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_by_day_and_country_latest AS (
  SELECT
    fct_bookings_rows.ds__day AS ds__day
    , dim_listings_latest_rows.country_latest AS listing__country_latest
    , SUM(fct_bookings_rows.__bookings) AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    dim_listings_latest_rows
  ON
    fct_bookings_rows.listing = dim_listings_latest_rows.listing
  GROUP BY
    fct_bookings_rows.ds__day
    , dim_listings_latest_rows.country_latest
)

, fct_views_rows AS (
  -- Read Elements From Semantic Model 'views_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS ds__day
    , listing_id AS listing
    , 1 AS __views
  FROM ***************************.fct_views
)

, views_by_day_and_country_latest AS (
  SELECT
    fct_views_rows.ds__day AS ds__day
    , dim_listings_latest_rows.country_latest AS listing__country_latest
    , SUM(fct_views_rows.__views) AS views
  FROM fct_views_rows
  LEFT OUTER JOIN
    dim_listings_latest_rows
  ON
    fct_views_rows.listing = dim_listings_latest_rows.listing
  GROUP BY
    fct_views_rows.ds__day
    , dim_listings_latest_rows.country_latest
)

, bookings_and_views_by_day_and_country_latest AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(bookings_by_day_and_country_latest.ds__day, views_by_day_and_country_latest.ds__day) AS ds__day
    , COALESCE(bookings_by_day_and_country_latest.listing__country_latest, views_by_day_and_country_latest.listing__country_latest) AS listing__country_latest
    , MAX(bookings_by_day_and_country_latest.bookings) AS bookings
    , MAX(views_by_day_and_country_latest.views) AS views
  FROM bookings_by_day_and_country_latest
  FULL OUTER JOIN
    views_by_day_and_country_latest
  ON
    (
      bookings_by_day_and_country_latest.listing__country_latest = views_by_day_and_country_latest.listing__country_latest
    ) AND (
      bookings_by_day_and_country_latest.ds__day = views_by_day_and_country_latest.ds__day
    )
  GROUP BY
    COALESCE(bookings_by_day_and_country_latest.ds__day, views_by_day_and_country_latest.ds__day)
    , COALESCE(bookings_by_day_and_country_latest.listing__country_latest, views_by_day_and_country_latest.listing__country_latest)
)

SELECT
  ds__day
  , listing__country_latest
  , CAST(bookings AS DOUBLE) / CAST(NULLIF(views, 0) AS DOUBLE) AS bookings_per_view
FROM bookings_and_views_by_day_and_country_latest
