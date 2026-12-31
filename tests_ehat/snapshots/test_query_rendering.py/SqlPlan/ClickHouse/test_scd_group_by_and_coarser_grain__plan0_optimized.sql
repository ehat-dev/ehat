test_name: test_scd_group_by_and_coarser_grain
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , toStartOfMonth(ds) AS metric_time__month
    , listing_id AS listing
    , 1 AS __family_bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_with_dim_listings AS (
  SELECT
    fct_bookings_rows.metric_time__month AS metric_time__month
    , dim_listings.capacity AS listing__capacity
    , fct_bookings_rows.__family_bookings AS family_bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.dim_listings
  ON
    (
      fct_bookings_rows.listing = dim_listings.listing_id
    ) AND (
      (
        fct_bookings_rows.metric_time__day >= dim_listings.active_from
      ) AND (
        (
          fct_bookings_rows.metric_time__day < dim_listings.active_to
        ) OR (
          dim_listings.active_to IS NULL
        )
      )
    )
)

, filtered_fct_bookings AS (
  SELECT
    family_bookings AS __family_bookings
    , listing__capacity
    , metric_time__month
  FROM fct_bookings_with_dim_listings
  WHERE listing__capacity > 2
)

SELECT
  metric_time__month
  , listing__capacity
  , SUM(__family_bookings) AS family_bookings
FROM filtered_fct_bookings
GROUP BY
  metric_time__month
  , listing__capacity
SETTINGS join_use_nulls = 1
