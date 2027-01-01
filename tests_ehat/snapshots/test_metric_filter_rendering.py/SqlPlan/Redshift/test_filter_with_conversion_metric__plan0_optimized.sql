test_name: test_filter_with_conversion_metric
test_filename: test_metric_filter_rendering.py
sql_engine: Redshift
---
WITH fct_visits_rows AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , user_id AS "user"
    , 1 AS __visits
  FROM ***************************.fct_visits
)

, dim_listings_latest_rows AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    user_id AS "user"
    , 1 AS __listings
  FROM ***************************.dim_listings_latest
)

, visits_by_user AS (
  SELECT
    fct_visits_rows."user"
    , SUM(__visits) AS __visits
  FROM fct_visits_rows
  GROUP BY
    fct_visits_rows."user"
)

, fct_buys_with_fct_visits AS (
  -- Dedupe the fanout with mf_internal_uuid in the conversion data set
  SELECT DISTINCT
    FIRST_VALUE(fct_visits_rows.__visits) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits
    , FIRST_VALUE(fct_visits_rows.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(fct_visits_rows."user") OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS "user"
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys AS __buys
  FROM fct_visits_rows
  INNER JOIN (
    -- Read Elements From Semantic Model 'buys_source'
    -- Metric Time Dimension 'ds'
    -- Add column with generated UUID
    SELECT
      DATE_TRUNC('day', ds) AS metric_time__day
      , user_id AS "user"
      , 1 AS __buys
      , CONCAT(CAST(RANDOM()*100000000 AS INT)::VARCHAR,CAST(RANDOM()*100000000 AS INT)::VARCHAR) AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits_rows."user" = fct_buys_rows."user"
    ) AND (
      (
        fct_visits_rows.metric_time__day <= fct_buys_rows.metric_time__day
      )
    )
)

, fct_buys_with_fct_visits_by_user AS (
  -- Find conversions for user within the range of INF
  SELECT
    fct_buys_with_fct_visits."user"
    , SUM(__buys) AS __buys
  FROM fct_buys_with_fct_visits
  GROUP BY
    fct_buys_with_fct_visits."user"
)

, visits_and_more_by_user AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(visits_by_user."user", fct_buys_with_fct_visits_by_user."user") AS "user"
    , MAX(visits_by_user.__visits) AS __visits
    , MAX(fct_buys_with_fct_visits_by_user.__buys) AS __buys
  FROM visits_by_user
  FULL OUTER JOIN
    fct_buys_with_fct_visits_by_user
  ON
    visits_by_user."user" = fct_buys_with_fct_visits_by_user."user"
  GROUP BY
    COALESCE(visits_by_user."user", fct_buys_with_fct_visits_by_user."user")
)

, dim_listings_latest_with_visits_and_more_by_user AS (
  SELECT
    CAST(visits_and_more_by_user.__buys AS DOUBLE PRECISION) / CAST(NULLIF(visits_and_more_by_user.__visits, 0) AS DOUBLE PRECISION) AS user__visit_buy_conversion_rate
    , dim_listings_latest_rows.__listings AS listings
  FROM dim_listings_latest_rows
  LEFT OUTER JOIN
    visits_and_more_by_user
  ON
    dim_listings_latest_rows."user" = visits_and_more_by_user."user"
)

SELECT
  SUM(listings) AS listings
FROM dim_listings_latest_with_visits_and_more_by_user
WHERE user__visit_buy_conversion_rate > 2
