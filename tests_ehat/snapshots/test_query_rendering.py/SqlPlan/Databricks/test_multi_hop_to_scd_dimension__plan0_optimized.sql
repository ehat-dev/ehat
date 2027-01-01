test_name: test_multi_hop_to_scd_dimension
test_filename: test_query_rendering.py
docstring:
  Tests conversion of a plan using an SCD dimension that is reached through another table.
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

, dim_lux_listing_id_mapping_with_dim_lux_listings AS (
  SELECT
    dim_lux_listings.valid_from AS lux_listing__window_start__day
    , dim_lux_listings.valid_to AS lux_listing__window_end__day
    , dim_lux_listing_id_mapping.listing_id AS listing
    , dim_lux_listings.is_confirmed_lux AS lux_listing__is_confirmed_lux
  FROM ***************************.dim_lux_listing_id_mapping
  LEFT OUTER JOIN
    ***************************.dim_lux_listings
  ON
    dim_lux_listing_id_mapping.lux_listing_id = dim_lux_listings.lux_listing_id
)

SELECT
  fct_bookings_rows.metric_time__day AS metric_time__day
  , dim_lux_listing_id_mapping_with_dim_lux_listings.lux_listing__is_confirmed_lux AS listing__lux_listing__is_confirmed_lux
  , SUM(fct_bookings_rows.__bookings) AS bookings
FROM fct_bookings_rows
LEFT OUTER JOIN
  dim_lux_listing_id_mapping_with_dim_lux_listings
ON
  (
    fct_bookings_rows.listing = dim_lux_listing_id_mapping_with_dim_lux_listings.listing
  ) AND (
    (
      fct_bookings_rows.metric_time__day >= dim_lux_listing_id_mapping_with_dim_lux_listings.lux_listing__window_start__day
    ) AND (
      (
        fct_bookings_rows.metric_time__day < dim_lux_listing_id_mapping_with_dim_lux_listings.lux_listing__window_end__day
      ) OR (
        dim_lux_listing_id_mapping_with_dim_lux_listings.lux_listing__window_end__day IS NULL
      )
    )
  )
GROUP BY
  fct_bookings_rows.metric_time__day
  , dim_lux_listing_id_mapping_with_dim_lux_listings.lux_listing__is_confirmed_lux
