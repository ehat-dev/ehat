test_name: test_join_to_scd_dimension
test_filename: test_query_rendering.py
docstring:
  Tests conversion of a plan using a dimension with a validity window inside a simple-metric input constraint.
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , listing_id AS listing
    , 1 AS __family_bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_with_dim_listings AS (
  SELECT
    fct_bookings_rows.metric_time__day AS metric_time__day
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

SELECT
  metric_time__day
  , SUM(family_bookings) AS family_bookings
FROM fct_bookings_with_dim_listings
WHERE listing__capacity > 2
GROUP BY
  metric_time__day
