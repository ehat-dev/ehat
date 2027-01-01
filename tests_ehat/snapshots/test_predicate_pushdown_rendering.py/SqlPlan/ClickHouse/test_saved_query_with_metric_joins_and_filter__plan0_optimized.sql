test_name: test_saved_query_with_metric_joins_and_filter
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests rendering a query where we join to a time spine and query the filter input.

  This should produce a SQL query that applies the filter outside of the time spine join.
sql_engine: ClickHouse
---
WITH pfe_6_cte AS (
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
  , CAST(bookings AS Nullable(Float64)) / CAST(NULLIF(views, 0) AS Nullable(Float64)) AS bookings_per_view
FROM (
  SELECT
    COALESCE(subq_41.listing__capacity_latest, subq_50.listing__capacity_latest) AS listing__capacity_latest
    , MAX(subq_41.bookings) AS bookings
    , MAX(subq_50.views) AS views
  FROM (
    SELECT
      listing__capacity_latest
      , SUM(__bookings) AS bookings
    FROM (
      SELECT
        bookings AS __bookings
        , listing__capacity_latest
      FROM (
        SELECT
          subq_32.metric_time__day AS metric_time__day
          , pfe_6_cte.is_lux_latest AS listing__is_lux_latest
          , pfe_6_cte.capacity_latest AS listing__capacity_latest
          , subq_32.__bookings AS bookings
        FROM (
          SELECT
            toStartOfDay(ds) AS metric_time__day
            , listing_id AS listing
            , 1 AS __bookings
          FROM ***************************.fct_bookings bookings_source_src_28000
        ) subq_32
        LEFT OUTER JOIN
          pfe_6_cte
        ON
          subq_32.listing = pfe_6_cte.listing
      ) subq_37
      WHERE (listing__is_lux_latest) AND (metric_time__day >= '2020-01-02')
    ) subq_38
    GROUP BY
      listing__capacity_latest
  ) subq_41
  FULL OUTER JOIN (
    SELECT
      listing__capacity_latest
      , SUM(__views) AS views
    FROM (
      SELECT
        views AS __views
        , listing__capacity_latest
      FROM (
        SELECT
          subq_43.metric_time__day AS metric_time__day
          , pfe_6_cte.is_lux_latest AS listing__is_lux_latest
          , pfe_6_cte.capacity_latest AS listing__capacity_latest
          , subq_43.__views AS views
        FROM (
          SELECT
            toStartOfDay(ds) AS metric_time__day
            , listing_id AS listing
            , 1 AS __views
          FROM ***************************.fct_views views_source_src_28000
        ) subq_43
        LEFT OUTER JOIN
          pfe_6_cte
        ON
          subq_43.listing = pfe_6_cte.listing
      ) subq_46
      WHERE (listing__is_lux_latest) AND (metric_time__day >= '2020-01-02')
    ) subq_47
    GROUP BY
      listing__capacity_latest
  ) subq_50
  ON
    subq_41.listing__capacity_latest = subq_50.listing__capacity_latest
  GROUP BY
    COALESCE(subq_41.listing__capacity_latest, subq_50.listing__capacity_latest)
) subq_51
SETTINGS join_use_nulls = 1
