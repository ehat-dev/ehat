test_name: test_conversion_metric_with_categorical_filter
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric with a categorical filter.
sql_engine: ClickHouse
---
WITH sma_28019_cte AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , user_id AS user
    , referrer_id AS visit__referrer_id
    , 1 AS __visits
  FROM ***************************.fct_visits visits_source_src_28000
)

SELECT
  metric_time__day AS metric_time__day
  , visit__referrer_id AS visit__referrer_id
  , CAST(__buys AS Nullable(Float64)) / CAST(NULLIF(__visits, 0) AS Nullable(Float64)) AS visit_buy_conversion_rate
FROM (
  SELECT
    COALESCE(subq_25.metric_time__day, subq_37.metric_time__day) AS metric_time__day
    , COALESCE(subq_25.visit__referrer_id, subq_37.visit__referrer_id) AS visit__referrer_id
    , MAX(subq_25.__visits) AS __visits
    , MAX(subq_37.__buys) AS __buys
  FROM (
    SELECT
      metric_time__day
      , visit__referrer_id
      , SUM(__visits) AS __visits
    FROM (
      SELECT
        visits AS __visits
        , visit__referrer_id
        , metric_time__day
      FROM (
        SELECT
          metric_time__day
          , visit__referrer_id
          , __visits AS visits
        FROM sma_28019_cte
      ) subq_22
      WHERE visit__referrer_id = 'ref_id_01'
    ) subq_23
    GROUP BY
      metric_time__day
      , visit__referrer_id
  ) subq_25
  FULL OUTER JOIN (
    SELECT
      metric_time__day
      , visit__referrer_id
      , SUM(__buys) AS __buys
    FROM (
      SELECT
        buys AS __buys
        , visit__referrer_id
        , metric_time__day
      FROM (
        SELECT
          metric_time__day
          , visit__referrer_id
          , __buys AS buys
        FROM (
          SELECT DISTINCT
            FIRST_VALUE(sma_28019_cte.__visits) OVER (
              PARTITION BY
                subq_31.user
                , subq_31.metric_time__day
                , subq_31.mf_internal_uuid
              ORDER BY
                sma_28019_cte.metric_time__day DESC
                , sma_28019_cte.visit__referrer_id
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS __visits
            , FIRST_VALUE(sma_28019_cte.visit__referrer_id) OVER (
              PARTITION BY
                subq_31.user
                , subq_31.metric_time__day
                , subq_31.mf_internal_uuid
              ORDER BY
                sma_28019_cte.metric_time__day DESC
                , sma_28019_cte.visit__referrer_id
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS visit__referrer_id
            , FIRST_VALUE(sma_28019_cte.metric_time__day) OVER (
              PARTITION BY
                subq_31.user
                , subq_31.metric_time__day
                , subq_31.mf_internal_uuid
              ORDER BY
                sma_28019_cte.metric_time__day DESC
                , sma_28019_cte.visit__referrer_id
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS metric_time__day
            , FIRST_VALUE(sma_28019_cte.user) OVER (
              PARTITION BY
                subq_31.user
                , subq_31.metric_time__day
                , subq_31.mf_internal_uuid
              ORDER BY
                sma_28019_cte.metric_time__day DESC
                , sma_28019_cte.visit__referrer_id
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS user
            , subq_31.mf_internal_uuid AS mf_internal_uuid
            , subq_31.__buys AS __buys
          FROM sma_28019_cte
          INNER JOIN (
            SELECT
              toStartOfDay(ds) AS metric_time__day
              , user_id AS user
              , 1 AS __buys
              , generateUUIDv4() AS mf_internal_uuid
            FROM ***************************.fct_buys buys_source_src_28000
          ) subq_31
          ON
            (
              sma_28019_cte.user = subq_31.user
            ) AND (
              (sma_28019_cte.metric_time__day <= subq_31.metric_time__day)
            )
        ) subq_32
      ) subq_33
      WHERE visit__referrer_id = 'ref_id_01'
    ) subq_34
    GROUP BY
      metric_time__day
      , visit__referrer_id
  ) subq_37
  ON
    (
      subq_25.visit__referrer_id = subq_37.visit__referrer_id
    ) AND (
      subq_25.metric_time__day = subq_37.metric_time__day
    )
  GROUP BY
    COALESCE(subq_25.metric_time__day, subq_37.metric_time__day)
    , COALESCE(subq_25.visit__referrer_id, subq_37.visit__referrer_id)
) subq_38
SETTINGS join_use_nulls = 1
