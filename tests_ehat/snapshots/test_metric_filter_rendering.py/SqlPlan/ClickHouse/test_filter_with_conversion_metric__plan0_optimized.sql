test_name: test_filter_with_conversion_metric
test_filename: test_metric_filter_rendering.py
sql_engine: ClickHouse
---
WITH fct_visits_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , user_id AS user
    , 1 AS __visits
  FROM ***************************.fct_visits
)

, dim_listings_latest_rows AS (
  SELECT
    user_id AS user
    , 1 AS __listings
  FROM ***************************.dim_listings_latest
)

, visits_by_user AS (
  SELECT
    fct_visits_rows.user
    , SUM(__visits) AS __visits
  FROM fct_visits_rows
  GROUP BY
    fct_visits_rows.user
)

, fct_buys_with_fct_visits AS (
  SELECT DISTINCT
    FIRST_VALUE(fct_visits_rows.__visits) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits
    , FIRST_VALUE(fct_visits_rows.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(fct_visits_rows.user) OVER (
      PARTITION BY
        fct_buys_rows.user
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS user
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys AS __buys
  FROM fct_visits_rows
  INNER JOIN (
    SELECT
      toStartOfDay(ds) AS metric_time__day
      , user_id AS user
      , 1 AS __buys
      , generateUUIDv4() AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits_rows.user = fct_buys_rows.user
    ) AND (
      (
        fct_visits_rows.metric_time__day <= fct_buys_rows.metric_time__day
      )
    )
)

, fct_buys_with_fct_visits_by_user AS (
  SELECT
    fct_buys_with_fct_visits.user
    , SUM(__buys) AS __buys
  FROM fct_buys_with_fct_visits
  GROUP BY
    fct_buys_with_fct_visits.user
)

, visits_and_more_by_user AS (
  SELECT
    COALESCE(visits_by_user.user, fct_buys_with_fct_visits_by_user.user) AS user
    , MAX(visits_by_user.__visits) AS __visits
    , MAX(fct_buys_with_fct_visits_by_user.__buys) AS __buys
  FROM visits_by_user
  FULL OUTER JOIN
    fct_buys_with_fct_visits_by_user
  ON
    visits_by_user.user = fct_buys_with_fct_visits_by_user.user
  GROUP BY
    COALESCE(visits_by_user.user, fct_buys_with_fct_visits_by_user.user)
)

, dim_listings_latest_with_visits_and_more_by_user AS (
  SELECT
    CAST(visits_and_more_by_user.__buys AS Nullable(Float64)) / CAST(NULLIF(visits_and_more_by_user.__visits, 0) AS Nullable(Float64)) AS user__visit_buy_conversion_rate
    , dim_listings_latest_rows.__listings AS listings
  FROM dim_listings_latest_rows
  LEFT OUTER JOIN
    visits_and_more_by_user
  ON
    dim_listings_latest_rows.user = visits_and_more_by_user.user
)

, filtered_dim_listings_latest AS (
  SELECT
    listings AS __listings
  FROM dim_listings_latest_with_visits_and_more_by_user
  WHERE user__visit_buy_conversion_rate > 2
)

SELECT
  SUM(__listings) AS listings
FROM filtered_dim_listings_latest
SETTINGS join_use_nulls = 1
