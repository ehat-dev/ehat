test_name: test_offset_metric_with_query_time_filters
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimizer behavior for a query against a derived offset metric.

  TODO: support metric time filters
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , listing_id AS listing
    , is_instant AS booking__is_instant
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_with_dim_listings_latest AS (
  SELECT
    fct_bookings_rows.metric_time__day AS metric_time__day
    , fct_bookings_rows.booking__is_instant AS booking__is_instant
    , dim_listings_latest.country AS listing__country_latest
    , fct_bookings_rows.__bookings AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_rows.listing = dim_listings_latest.listing_id
)

, filtered_fct_bookings AS (
  SELECT
    bookings AS __bookings
    , listing__country_latest
    , metric_time__day
  FROM fct_bookings_with_dim_listings_latest
  WHERE booking__is_instant
)

, bookings_by_day_and_country_latest AS (
  SELECT
    metric_time__day
    , listing__country_latest
    , SUM(__bookings) AS __bookings
  FROM filtered_fct_bookings
  GROUP BY
    metric_time__day
    , listing__country_latest
)

, bookings_2_weeks_ago_by_day_and_more AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookings_by_day_and_country_latest.listing__country_latest AS listing__country_latest
    , bookings_by_day_and_country_latest.__bookings AS bookings_2_weeks_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookings_by_day_and_country_latest
  ON
    addDays(mf_time_spine.ds, -14) = bookings_by_day_and_country_latest.metric_time__day
)

, bookings_and_more_by_day_and_country_latest AS (
  SELECT
    COALESCE(bookings_by_day_and_country_latest.metric_time__day, bookings_2_weeks_ago_by_day_and_more.metric_time__day) AS metric_time__day
    , COALESCE(bookings_by_day_and_country_latest.listing__country_latest, bookings_2_weeks_ago_by_day_and_more.listing__country_latest) AS listing__country_latest
    , MAX(bookings_by_day_and_country_latest.__bookings) AS bookings
    , MAX(bookings_2_weeks_ago_by_day_and_more.bookings_2_weeks_ago) AS bookings_2_weeks_ago
  FROM bookings_by_day_and_country_latest
  FULL OUTER JOIN
    bookings_2_weeks_ago_by_day_and_more
  ON
    (
      bookings_by_day_and_country_latest.listing__country_latest = bookings_2_weeks_ago_by_day_and_more.listing__country_latest
    ) AND (
      bookings_by_day_and_country_latest.metric_time__day = bookings_2_weeks_ago_by_day_and_more.metric_time__day
    )
  GROUP BY
    COALESCE(bookings_by_day_and_country_latest.metric_time__day, bookings_2_weeks_ago_by_day_and_more.metric_time__day)
    , COALESCE(bookings_by_day_and_country_latest.listing__country_latest, bookings_2_weeks_ago_by_day_and_more.listing__country_latest)
)

SELECT
  metric_time__day
  , listing__country_latest
  , bookings - bookings_2_weeks_ago AS bookings_growth_2_weeks
FROM bookings_and_more_by_day_and_country_latest
SETTINGS join_use_nulls = 1
