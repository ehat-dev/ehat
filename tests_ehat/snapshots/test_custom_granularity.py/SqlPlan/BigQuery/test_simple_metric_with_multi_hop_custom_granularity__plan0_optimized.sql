test_name: test_simple_metric_with_multi_hop_custom_granularity
test_filename: test_custom_granularity.py
docstring:
  Test simple metric with a multi hop dimension and custom grain.
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds_partitioned, day) AS ds_partitioned__day
    , listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, dim_listings_latest_with_dim_users AS (
  SELECT
    TIMESTAMP_TRUNC(dim_users.ds, day) AS user__ds__day
    , TIMESTAMP_TRUNC(dim_users.ds_partitioned, day) AS user__ds_partitioned__day
    , dim_listings_latest.listing_id AS listing
  FROM ***************************.dim_listings_latest
  LEFT OUTER JOIN
    ***************************.dim_users
  ON
    dim_listings_latest.user_id = dim_users.user_id
)

SELECT
  mf_time_spine.alien_day AS listing__user__ds__alien_day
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
LEFT OUTER JOIN
  ***************************.mf_time_spine
ON
  dim_listings_latest_with_dim_users.user__ds__day = mf_time_spine.ds
GROUP BY
  listing__user__ds__alien_day
