test_name: test_fill_nulls_time_spine_metric_predicate_pushdown
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimizer behavior for a metric with a time spine and fill_nulls_with enabled.

  TODO: support metric time filters
sql_engine: ClickHouse
---
WITH am_2_cte AS (
  SELECT
    metric_time__day
    , listing__country_latest
    , SUM(__bookings_fill_nulls_with_0) AS __bookings_fill_nulls_with_0
  FROM (
    SELECT
      bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
      , listing__country_latest
      , metric_time__day
    FROM (
      SELECT
        subq_33.metric_time__day AS metric_time__day
        , subq_33.booking__is_instant AS booking__is_instant
        , listings_latest_src_28000.country AS listing__country_latest
        , subq_33.__bookings_fill_nulls_with_0 AS bookings_fill_nulls_with_0
      FROM (
        SELECT
          toStartOfDay(ds) AS metric_time__day
          , listing_id AS listing
          , is_instant AS booking__is_instant
          , 1 AS __bookings_fill_nulls_with_0
        FROM ***************************.fct_bookings bookings_source_src_28000
      ) subq_33
      LEFT OUTER JOIN
        ***************************.dim_listings_latest listings_latest_src_28000
      ON
        subq_33.listing = listings_latest_src_28000.listing_id
    ) subq_38
    WHERE booking__is_instant
  ) subq_39
  GROUP BY
    metric_time__day
    , listing__country_latest
)

, pfe_14_cte AS (
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine time_spine_src_28006
)

SELECT
  metric_time__day AS metric_time__day
  , listing__country_latest AS listing__country_latest
  , bookings_fill_nulls_with_0 - bookings_2_weeks_ago AS bookings_growth_2_weeks_fill_nulls_with_0
FROM (
  SELECT
    COALESCE(subq_47.metric_time__day, subq_51.metric_time__day) AS metric_time__day
    , COALESCE(subq_47.listing__country_latest, subq_51.listing__country_latest) AS listing__country_latest
    , COALESCE(MAX(subq_47.bookings_fill_nulls_with_0), 0) AS bookings_fill_nulls_with_0
    , COALESCE(MAX(subq_51.bookings_2_weeks_ago), 0) AS bookings_2_weeks_ago
  FROM (
    SELECT
      metric_time__day
      , listing__country_latest
      , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
    FROM (
      SELECT
        pfe_14_cte.metric_time__day AS metric_time__day
        , am_2_cte.listing__country_latest AS listing__country_latest
        , am_2_cte.__bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
      FROM pfe_14_cte
      LEFT OUTER JOIN
        am_2_cte
      ON
        pfe_14_cte.metric_time__day = am_2_cte.metric_time__day
    ) subq_46
  ) subq_47
  FULL OUTER JOIN (
    SELECT
      metric_time__day
      , listing__country_latest
      , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_2_weeks_ago
    FROM (
      SELECT
        pfe_14_cte.metric_time__day AS metric_time__day
        , am_2_cte.listing__country_latest AS listing__country_latest
        , am_2_cte.__bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
      FROM pfe_14_cte
      LEFT OUTER JOIN
        am_2_cte
      ON
        addDays(pfe_14_cte.metric_time__day, -14) = am_2_cte.metric_time__day
    ) subq_50
  ) subq_51
  ON
    (
      subq_47.listing__country_latest = subq_51.listing__country_latest
    ) AND (
      subq_47.metric_time__day = subq_51.metric_time__day
    )
  GROUP BY
    COALESCE(subq_47.metric_time__day, subq_51.metric_time__day)
    , COALESCE(subq_47.listing__country_latest, subq_51.listing__country_latest)
) subq_52
SETTINGS join_use_nulls = 1
