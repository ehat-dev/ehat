test_name: test_conversion_metric_query_filters
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimizer behavior for a simple predicate on a conversion metric.
sql_engine: ClickHouse
---
WITH jso_2_cte AS (
  SELECT
    users_latest_src_28000.home_state_latest AS user__home_state_latest
    , subq_27.metric_time__day AS metric_time__day
    , subq_27.user AS user
    , subq_27.visit__referrer_id AS visit__referrer_id
    , subq_27.__visits AS __visits
  FROM (
    SELECT
      toStartOfDay(ds) AS metric_time__day
      , user_id AS user
      , referrer_id AS visit__referrer_id
      , 1 AS __visits
    FROM ***************************.fct_visits visits_source_src_28000
  ) subq_27
  LEFT OUTER JOIN
    ***************************.dim_users_latest users_latest_src_28000
  ON
    subq_27.user = users_latest_src_28000.user_id
)

SELECT
  metric_time__day AS metric_time__day
  , user__home_state_latest AS user__home_state_latest
  , CAST(__buys AS Nullable(Float64)) / CAST(NULLIF(__visits, 0) AS Nullable(Float64)) AS visit_buy_conversion_rate_7days
FROM (
  SELECT
    COALESCE(subq_34.metric_time__day, subq_46.metric_time__day) AS metric_time__day
    , COALESCE(subq_34.user__home_state_latest, subq_46.user__home_state_latest) AS user__home_state_latest
    , MAX(subq_34.__visits) AS __visits
    , MAX(subq_46.__buys) AS __buys
  FROM (
    SELECT
      metric_time__day
      , user__home_state_latest
      , SUM(__visits) AS __visits
    FROM (
      SELECT
        visits AS __visits
        , user__home_state_latest
        , metric_time__day
      FROM (
        SELECT
          metric_time__day
          , visit__referrer_id
          , user__home_state_latest
          , __visits AS visits
        FROM jso_2_cte
      ) subq_31
      WHERE visit__referrer_id = '123456'
    ) subq_32
    GROUP BY
      metric_time__day
      , user__home_state_latest
  ) subq_34
  FULL OUTER JOIN (
    SELECT
      metric_time__day
      , user__home_state_latest
      , SUM(__buys) AS __buys
    FROM (
      SELECT
        buys AS __buys
        , user__home_state_latest
        , metric_time__day
      FROM (
        SELECT
          metric_time__day
          , visit__referrer_id
          , user__home_state_latest
          , __buys AS buys
        FROM (
          SELECT DISTINCT
            FIRST_VALUE(jso_2_cte.__visits) OVER (
              PARTITION BY
                subq_40.user
                , subq_40.metric_time__day
                , subq_40.mf_internal_uuid
              ORDER BY
                jso_2_cte.metric_time__day DESC
                , jso_2_cte.user__home_state_latest
                , jso_2_cte.visit__referrer_id
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS __visits
            , FIRST_VALUE(jso_2_cte.visit__referrer_id) OVER (
              PARTITION BY
                subq_40.user
                , subq_40.metric_time__day
                , subq_40.mf_internal_uuid
              ORDER BY
                jso_2_cte.metric_time__day DESC
                , jso_2_cte.user__home_state_latest
                , jso_2_cte.visit__referrer_id
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS visit__referrer_id
            , FIRST_VALUE(jso_2_cte.user__home_state_latest) OVER (
              PARTITION BY
                subq_40.user
                , subq_40.metric_time__day
                , subq_40.mf_internal_uuid
              ORDER BY
                jso_2_cte.metric_time__day DESC
                , jso_2_cte.user__home_state_latest
                , jso_2_cte.visit__referrer_id
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS user__home_state_latest
            , FIRST_VALUE(jso_2_cte.metric_time__day) OVER (
              PARTITION BY
                subq_40.user
                , subq_40.metric_time__day
                , subq_40.mf_internal_uuid
              ORDER BY
                jso_2_cte.metric_time__day DESC
                , jso_2_cte.user__home_state_latest
                , jso_2_cte.visit__referrer_id
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS metric_time__day
            , FIRST_VALUE(jso_2_cte.user) OVER (
              PARTITION BY
                subq_40.user
                , subq_40.metric_time__day
                , subq_40.mf_internal_uuid
              ORDER BY
                jso_2_cte.metric_time__day DESC
                , jso_2_cte.user__home_state_latest
                , jso_2_cte.visit__referrer_id
              ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            ) AS user
            , subq_40.mf_internal_uuid AS mf_internal_uuid
            , subq_40.__buys AS __buys
          FROM jso_2_cte
          INNER JOIN (
            SELECT
              toStartOfDay(ds) AS metric_time__day
              , user_id AS user
              , 1 AS __buys
              , generateUUIDv4() AS mf_internal_uuid
            FROM ***************************.fct_buys buys_source_src_28000
          ) subq_40
          ON
            (
              jso_2_cte.user = subq_40.user
            ) AND (
              (
                jso_2_cte.metric_time__day <= subq_40.metric_time__day
              ) AND (
                jso_2_cte.metric_time__day > addDays(subq_40.metric_time__day, -7)
              )
            )
        ) subq_41
      ) subq_42
      WHERE visit__referrer_id = '123456'
    ) subq_43
    GROUP BY
      metric_time__day
      , user__home_state_latest
  ) subq_46
  ON
    (
      subq_34.user__home_state_latest = subq_46.user__home_state_latest
    ) AND (
      subq_34.metric_time__day = subq_46.metric_time__day
    )
  GROUP BY
    COALESCE(subq_34.metric_time__day, subq_46.metric_time__day)
    , COALESCE(subq_34.user__home_state_latest, subq_46.user__home_state_latest)
) subq_47
SETTINGS join_use_nulls = 1
