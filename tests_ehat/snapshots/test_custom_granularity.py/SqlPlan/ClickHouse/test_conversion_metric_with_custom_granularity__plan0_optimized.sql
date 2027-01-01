test_name: test_conversion_metric_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: ClickHouse
---
WITH jcg_2_cte AS (
  SELECT
    subq_20.ds__day AS metric_time__day
    , subq_20.user AS user
    , subq_20.__visits AS __visits
    , subq_21.alien_day AS metric_time__alien_day
  FROM (
    SELECT
      1 AS __visits
      , toStartOfDay(ds) AS ds__day
      , user_id AS user
    FROM ***************************.fct_visits visits_source_src_28000
  ) subq_20
  LEFT OUTER JOIN
    ***************************.mf_time_spine subq_21
  ON
    subq_20.ds__day = subq_21.ds
)

SELECT
  metric_time__alien_day AS metric_time__alien_day
  , CAST(__buys AS Nullable(Float64)) / CAST(NULLIF(__visits, 0) AS Nullable(Float64)) AS visit_buy_conversion_rate_7days
FROM (
  SELECT
    COALESCE(subq_25.metric_time__alien_day, subq_36.metric_time__alien_day) AS metric_time__alien_day
    , MAX(subq_25.__visits) AS __visits
    , MAX(subq_36.__buys) AS __buys
  FROM (
    SELECT
      metric_time__alien_day
      , SUM(__visits) AS __visits
    FROM jcg_2_cte
    GROUP BY
      metric_time__alien_day
  ) subq_25
  FULL OUTER JOIN (
    SELECT
      metric_time__alien_day
      , SUM(__buys) AS __buys
    FROM (
      SELECT DISTINCT
        FIRST_VALUE(jcg_2_cte.__visits) OVER (
          PARTITION BY
            subq_31.user
            , subq_31.metric_time__day
            , subq_31.mf_internal_uuid
          ORDER BY jcg_2_cte.metric_time__day DESC
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS __visits
        , FIRST_VALUE(jcg_2_cte.metric_time__alien_day) OVER (
          PARTITION BY
            subq_31.user
            , subq_31.metric_time__day
            , subq_31.mf_internal_uuid
          ORDER BY jcg_2_cte.metric_time__day DESC
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS metric_time__alien_day
        , FIRST_VALUE(jcg_2_cte.metric_time__day) OVER (
          PARTITION BY
            subq_31.user
            , subq_31.metric_time__day
            , subq_31.mf_internal_uuid
          ORDER BY jcg_2_cte.metric_time__day DESC
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS metric_time__day
        , FIRST_VALUE(jcg_2_cte.user) OVER (
          PARTITION BY
            subq_31.user
            , subq_31.metric_time__day
            , subq_31.mf_internal_uuid
          ORDER BY jcg_2_cte.metric_time__day DESC
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS user
        , subq_31.mf_internal_uuid AS mf_internal_uuid
        , subq_31.__buys AS __buys
      FROM jcg_2_cte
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
          jcg_2_cte.user = subq_31.user
        ) AND (
          (
            jcg_2_cte.metric_time__day <= subq_31.metric_time__day
          ) AND (
            jcg_2_cte.metric_time__day > addDays(subq_31.metric_time__day, -7)
          )
        )
    ) subq_32
    GROUP BY
      metric_time__alien_day
  ) subq_36
  ON
    subq_25.metric_time__alien_day = subq_36.metric_time__alien_day
  GROUP BY
    COALESCE(subq_25.metric_time__alien_day, subq_36.metric_time__alien_day)
) subq_37
SETTINGS join_use_nulls = 1
