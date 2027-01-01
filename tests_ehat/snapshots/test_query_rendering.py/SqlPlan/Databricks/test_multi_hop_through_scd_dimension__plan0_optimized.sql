test_name: test_multi_hop_through_scd_dimension
test_filename: test_query_rendering.py
docstring:
  Tests conversion of a plan using a dimension that is reached through an SCD table.
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, dim_listings_with_dim_users_latest AS (
  SELECT
    dim_listings.active_from AS window_start__day
    , dim_listings.active_to AS window_end__day
    , dim_listings.listing_id AS listing
    , dim_users_latest.home_state_latest AS user__home_state_latest
  FROM ***************************.dim_listings
  LEFT OUTER JOIN
    ***************************.dim_users_latest
  ON
    dim_listings.user_id = dim_users_latest.user_id
)

SELECT
  fct_bookings_rows.metric_time__day AS metric_time__day
  , dim_listings_with_dim_users_latest.user__home_state_latest AS listing__user__home_state_latest
  , SUM(fct_bookings_rows.__bookings) AS bookings
FROM fct_bookings_rows
LEFT OUTER JOIN
  dim_listings_with_dim_users_latest
ON
  (
    fct_bookings_rows.listing = dim_listings_with_dim_users_latest.listing
  ) AND (
    (
      fct_bookings_rows.metric_time__day >= dim_listings_with_dim_users_latest.window_start__day
    ) AND (
      (
        fct_bookings_rows.metric_time__day < dim_listings_with_dim_users_latest.window_end__day
      ) OR (
        dim_listings_with_dim_users_latest.window_end__day IS NULL
      )
    )
  )
GROUP BY
  fct_bookings_rows.metric_time__day
  , dim_listings_with_dim_users_latest.user__home_state_latest
