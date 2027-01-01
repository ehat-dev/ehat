test_name: test_fill_nulls_time_spine_metric_predicate_pushdown
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimizer behavior for a metric with a time spine and fill_nulls_with enabled.

  TODO: support metric time filters
sql_engine: Postgres
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , listing_id AS listing
    , is_instant AS booking__is_instant
    , 1 AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
)

, fct_bookings_with_dim_listings_latest AS (
  SELECT
    fct_bookings_rows.metric_time__day AS metric_time__day
    , fct_bookings_rows.booking__is_instant AS booking__is_instant
    , dim_listings_latest.country AS listing__country_latest
    , fct_bookings_rows.__bookings_fill_nulls_with_0 AS bookings_fill_nulls_with_0
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_rows.listing = dim_listings_latest.listing_id
)

, bookings_fill_nulls_with_0_by_day_and_more AS (
  SELECT
    metric_time__day
    , listing__country_latest
    , SUM(bookings_fill_nulls_with_0) AS __bookings_fill_nulls_with_0
  FROM fct_bookings_with_dim_listings_latest
  WHERE booking__is_instant
  GROUP BY
    metric_time__day
    , listing__country_latest
)

, mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
)

, bookings_fill_nulls_with_0_by_day_and_more_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_fill_nulls_with_0_by_day_and_more.listing__country_latest AS listing__country_latest
    , bookings_fill_nulls_with_0_by_day_and_more.__bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
  FROM mf_time_spine_rows
  LEFT OUTER JOIN
    bookings_fill_nulls_with_0_by_day_and_more
  ON
    mf_time_spine_rows.metric_time__day = bookings_fill_nulls_with_0_by_day_and_more.metric_time__day
)

, bookings_fill_nulls_with_0_by_day_and_more_3 AS (
  SELECT
    metric_time__day
    , listing__country_latest
    , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
  FROM bookings_fill_nulls_with_0_by_day_and_more_2
)

, bookings_fill_nulls_with_0_by_day_and_more_4 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_fill_nulls_with_0_by_day_and_more.listing__country_latest AS listing__country_latest
    , bookings_fill_nulls_with_0_by_day_and_more.__bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
  FROM mf_time_spine_rows
  LEFT OUTER JOIN
    bookings_fill_nulls_with_0_by_day_and_more
  ON
    mf_time_spine_rows.metric_time__day - MAKE_INTERVAL(days => 14) = bookings_fill_nulls_with_0_by_day_and_more.metric_time__day
)

, bookings_2_weeks_ago_by_day_and_more AS (
  SELECT
    metric_time__day
    , listing__country_latest
    , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_2_weeks_ago
  FROM bookings_fill_nulls_with_0_by_day_and_more_4
)

, bookings_fill_nulls_with_0_and_more_by_day_and_more AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(bookings_fill_nulls_with_0_by_day_and_more_3.metric_time__day, bookings_2_weeks_ago_by_day_and_more.metric_time__day) AS metric_time__day
    , COALESCE(bookings_fill_nulls_with_0_by_day_and_more_3.listing__country_latest, bookings_2_weeks_ago_by_day_and_more.listing__country_latest) AS listing__country_latest
    , COALESCE(MAX(bookings_fill_nulls_with_0_by_day_and_more_3.bookings_fill_nulls_with_0), 0) AS bookings_fill_nulls_with_0
    , COALESCE(MAX(bookings_2_weeks_ago_by_day_and_more.bookings_2_weeks_ago), 0) AS bookings_2_weeks_ago
  FROM bookings_fill_nulls_with_0_by_day_and_more_3
  FULL OUTER JOIN
    bookings_2_weeks_ago_by_day_and_more
  ON
    (
      bookings_fill_nulls_with_0_by_day_and_more_3.listing__country_latest = bookings_2_weeks_ago_by_day_and_more.listing__country_latest
    ) AND (
      bookings_fill_nulls_with_0_by_day_and_more_3.metric_time__day = bookings_2_weeks_ago_by_day_and_more.metric_time__day
    )
  GROUP BY
    COALESCE(bookings_fill_nulls_with_0_by_day_and_more_3.metric_time__day, bookings_2_weeks_ago_by_day_and_more.metric_time__day)
    , COALESCE(bookings_fill_nulls_with_0_by_day_and_more_3.listing__country_latest, bookings_2_weeks_ago_by_day_and_more.listing__country_latest)
)

SELECT
  metric_time__day
  , listing__country_latest
  , bookings_fill_nulls_with_0 - bookings_2_weeks_ago AS bookings_growth_2_weeks_fill_nulls_with_0
FROM bookings_fill_nulls_with_0_and_more_by_day_and_more
