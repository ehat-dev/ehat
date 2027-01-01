test_name: test_conversion_metric_with_custom_granularity_filter
test_filename: test_custom_granularity.py
sql_engine: ClickHouse
---
WITH jcg_2_cte AS (
  SELECT
    subq_22.ds__day AS metric_time__day
    , subq_22.user AS user
    , subq_22.__visits AS __visits
    , subq_23.alien_day AS metric_time__alien_day
  FROM (
    SELECT
      1 AS __visits
      , toStartOfDay(ds) AS ds__day
      , user_id AS user
    FROM ***************************.fct_visits visits_source_src_28000
  ) subq_22
  LEFT OUTER JOIN
    ***************************.mf_time_spine subq_23
  ON
    subq_22.ds__day = subq_23.ds
)

SELECT
  metric_time__alien_day AS metric_time__alien_day
  , CAST(__buys AS Nullable(Float64)) / CAST(NULLIF(__visits, 0) AS Nullable(Float64)) AS visit_buy_conversion_rate_7days
FROM (
  SELECT
    COALESCE(subq_28.metric_time__alien_day, subq_40.metric_time__alien_day) AS metric_time__alien_day
    , MAX(subq_28.__visits) AS __visits
    , MAX(subq_40.__buys) AS __buys
  FROM (
    SELECT
      metric_time__alien_day
      , SUM(__visits) AS __visits
    FROM (
      SELECT
        visits AS __visits
        , metric_time__alien_day
      FROM (
        SELECT
          metric_time__alien_day
          , __visits AS visits
        FROM jcg_2_cte
      ) subq_25
      WHERE metric_time__alien_day = '2020-01-01'
    ) subq_26
    GROUP BY
      metric_time__alien_day
  ) subq_28
  FULL OUTER JOIN (
    SELECT
      metric_time__alien_day
      , SUM(__buys) AS __buys
    FROM (
      SELECT
        buys AS __buys
        , metric_time__alien_day
      FROM (
        SELECT
          metric_time__alien_day
          , __buys AS buys
        FROM (
          SELECT DISTINCT
            FIRST_VALUE(jcg_2_cte.__visits) OVER (
              PARTITION BY
                subq_34.user
                , subq_34.metric_time__day
                , subq_34.mf_internal_uuid
              ORDER BY jcg_2_cte.metric_time__day DESC
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS __visits
            , FIRST_VALUE(jcg_2_cte.metric_time__alien_day) OVER (
              PARTITION BY
                subq_34.user
                , subq_34.metric_time__day
                , subq_34.mf_internal_uuid
              ORDER BY jcg_2_cte.metric_time__day DESC
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS metric_time__alien_day
            , FIRST_VALUE(jcg_2_cte.metric_time__day) OVER (
              PARTITION BY
                subq_34.user
                , subq_34.metric_time__day
                , subq_34.mf_internal_uuid
              ORDER BY jcg_2_cte.metric_time__day DESC
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS metric_time__day
            , FIRST_VALUE(jcg_2_cte.user) OVER (
              PARTITION BY
                subq_34.user
                , subq_34.metric_time__day
                , subq_34.mf_internal_uuid
              ORDER BY jcg_2_cte.metric_time__day DESC
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS user
            , subq_34.mf_internal_uuid AS mf_internal_uuid
            , subq_34.__buys AS __buys
          FROM jcg_2_cte
          INNER JOIN (
            SELECT
              toStartOfDay(ds) AS metric_time__day
              , user_id AS user
              , 1 AS __buys
              , generateUUIDv4() AS mf_internal_uuid
            FROM ***************************.fct_buys buys_source_src_28000
          ) subq_34
          ON
            (
              jcg_2_cte.user = subq_34.user
            ) AND (
              (
                jcg_2_cte.metric_time__day <= subq_34.metric_time__day
              ) AND (
                jcg_2_cte.metric_time__day > addDays(subq_34.metric_time__day, -7)
              )
            )
        ) subq_35
      ) subq_36
      WHERE metric_time__alien_day = '2020-01-01'
    ) subq_37
    GROUP BY
      metric_time__alien_day
  ) subq_40
  ON
    subq_28.metric_time__alien_day = subq_40.metric_time__alien_day
  GROUP BY
    COALESCE(subq_28.metric_time__alien_day, subq_40.metric_time__alien_day)
) subq_41
SETTINGS join_use_nulls = 1
