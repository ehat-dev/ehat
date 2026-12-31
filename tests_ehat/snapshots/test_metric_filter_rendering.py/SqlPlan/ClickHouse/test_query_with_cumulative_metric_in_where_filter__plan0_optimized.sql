test_name: test_query_with_cumulative_metric_in_where_filter
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a query with a cumulative metric in the query-level where filter.

  Note this cumulative metric has no window / grain to date.
sql_engine: ClickHouse
---
WITH dim_listings_latest_rows AS (
  SELECT
    user_id AS user
    , 1 AS __listings
  FROM ***************************.dim_listings_latest
)

, revenue_all_time_by_user AS (
  SELECT
    user_id AS user
    , SUM(revenue) AS user__revenue_all_time
  FROM ***************************.fct_revenue
  GROUP BY
    user_id
)

, dim_listings_latest_with_revenue_all_time_by_user AS (
  SELECT
    revenue_all_time_by_user.user__revenue_all_time AS user__revenue_all_time
    , dim_listings_latest_rows.__listings AS listings
  FROM dim_listings_latest_rows
  LEFT OUTER JOIN
    revenue_all_time_by_user
  ON
    dim_listings_latest_rows.user = revenue_all_time_by_user.user
)

, filtered_dim_listings_latest AS (
  SELECT
    listings AS __listings
  FROM dim_listings_latest_with_revenue_all_time_by_user
  WHERE user__revenue_all_time > 1
)

SELECT
  SUM(__listings) AS listings
FROM filtered_dim_listings_latest
SETTINGS join_use_nulls = 1
