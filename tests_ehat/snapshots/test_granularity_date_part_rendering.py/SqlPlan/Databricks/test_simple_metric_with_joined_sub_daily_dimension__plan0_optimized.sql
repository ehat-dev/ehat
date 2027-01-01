test_name: test_simple_metric_with_joined_sub_daily_dimension
test_filename: test_granularity_date_part_rendering.py
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds_partitioned) AS ds_partitioned__day
    , listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, dim_listings_latest_with_dim_users AS (
  SELECT
    DATE_TRUNC('day', dim_users.ds_partitioned) AS user__ds_partitioned__day
    , DATE_TRUNC('minute', dim_users.bio_added_ts) AS user__bio_added_ts__minute
    , dim_listings_latest.listing_id AS listing
  FROM ***************************.dim_listings_latest
  LEFT OUTER JOIN
    ***************************.dim_users
  ON
    dim_listings_latest.user_id = dim_users.user_id
)

SELECT
  dim_listings_latest_with_dim_users.user__bio_added_ts__minute AS listing__user__bio_added_ts__minute
  , SUM(fct_bookings_rows.__bookings) AS bookings
FROM fct_bookings_rows
LEFT OUTER JOIN
  dim_listings_latest_with_dim_users
ON
  (
    fct_bookings_rows.listing = dim_listings_latest_with_dim_users.listing
  ) AND (
    fct_bookings_rows.ds_partitioned__day = dim_listings_latest_with_dim_users.user__ds_partitioned__day
  )
GROUP BY
  dim_listings_latest_with_dim_users.user__bio_added_ts__minute
