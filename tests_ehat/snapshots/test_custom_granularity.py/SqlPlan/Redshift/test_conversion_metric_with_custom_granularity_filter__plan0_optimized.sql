test_name: test_conversion_metric_with_custom_granularity_filter
test_filename: test_custom_granularity.py
sql_engine: Redshift
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH jcg_2_cte AS (
  -- Metric Time Dimension 'ds'
  -- Join to Custom Granularity Dataset
  SELECT
    subq_22.ds__day AS metric_time__day
    , subq_22."user" AS "user"
    , subq_22.__visits AS __visits
    , subq_23.alien_day AS metric_time__alien_day
  FROM (
    -- Read Elements From Semantic Model 'visits_source'
    SELECT
      1 AS __visits
      , DATE_TRUNC('day', ds) AS ds__day
      , user_id AS "user"
    FROM ***************************.fct_visits visits_source_src_28000
  ) subq_22
  LEFT OUTER JOIN
    ***************************.mf_time_spine subq_23
  ON
    subq_22.ds__day = subq_23.ds
)

SELECT
  metric_time__alien_day AS metric_time__alien_day
  , CAST(__buys AS DOUBLE PRECISION) / CAST(NULLIF(__visits, 0) AS DOUBLE PRECISION) AS visit_buy_conversion_rate_7days
FROM (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(subq_28.metric_time__alien_day, subq_40.metric_time__alien_day) AS metric_time__alien_day
    , MAX(subq_28.__visits) AS __visits
    , MAX(subq_40.__buys) AS __buys
  FROM (
    -- Constrain Output with WHERE
    -- Select: ['__visits', 'metric_time__alien_day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      metric_time__alien_day
      , SUM(visits) AS __visits
    FROM (
      -- Read From CTE For node_id=jcg_2
      -- Select: ['__visits', 'metric_time__alien_day']
      SELECT
        metric_time__alien_day
        , __visits AS visits
      FROM jcg_2_cte
    ) subq_25
    WHERE metric_time__alien_day = '2020-01-01'
    GROUP BY
      metric_time__alien_day
  ) subq_28
  FULL OUTER JOIN (
    -- Constrain Output with WHERE
    -- Select: ['__buys', 'metric_time__alien_day']
    -- Select: ['__buys', 'metric_time__alien_day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      metric_time__alien_day
      , SUM(buys) AS __buys
    FROM (
      -- Find conversions for user within the range of 7 day
      SELECT
        metric_time__alien_day
        , __buys AS buys
      FROM (
        -- Dedupe the fanout with mf_internal_uuid in the conversion data set
        SELECT DISTINCT
          FIRST_VALUE(jcg_2_cte.__visits) OVER (
            PARTITION BY
              subq_34."user"
              , subq_34.metric_time__day
              , subq_34.mf_internal_uuid
            ORDER BY jcg_2_cte.metric_time__day DESC
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
          ) AS __visits
          , FIRST_VALUE(jcg_2_cte.metric_time__alien_day) OVER (
            PARTITION BY
              subq_34."user"
              , subq_34.metric_time__day
              , subq_34.mf_internal_uuid
            ORDER BY jcg_2_cte.metric_time__day DESC
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
          ) AS metric_time__alien_day
          , FIRST_VALUE(jcg_2_cte.metric_time__day) OVER (
            PARTITION BY
              subq_34."user"
              , subq_34.metric_time__day
              , subq_34.mf_internal_uuid
            ORDER BY jcg_2_cte.metric_time__day DESC
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
          ) AS metric_time__day
          , FIRST_VALUE(jcg_2_cte."user") OVER (
            PARTITION BY
              subq_34."user"
              , subq_34.metric_time__day
              , subq_34.mf_internal_uuid
            ORDER BY jcg_2_cte.metric_time__day DESC
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
          ) AS "user"
          , subq_34.mf_internal_uuid AS mf_internal_uuid
          , subq_34.__buys AS __buys
        FROM jcg_2_cte
        INNER JOIN (
          -- Read Elements From Semantic Model 'buys_source'
          -- Metric Time Dimension 'ds'
          -- Add column with generated UUID
          SELECT
            DATE_TRUNC('day', ds) AS metric_time__day
            , user_id AS "user"
            , 1 AS __buys
            , CONCAT(CAST(RANDOM()*100000000 AS INT)::VARCHAR,CAST(RANDOM()*100000000 AS INT)::VARCHAR) AS mf_internal_uuid
          FROM ***************************.fct_buys buys_source_src_28000
        ) subq_34
        ON
          (
            jcg_2_cte."user" = subq_34."user"
          ) AND (
            (
              jcg_2_cte.metric_time__day <= subq_34.metric_time__day
            ) AND (
              jcg_2_cte.metric_time__day > DATEADD(day, -7, subq_34.metric_time__day)
            )
          )
      ) subq_35
    ) subq_36
    WHERE metric_time__alien_day = '2020-01-01'
    GROUP BY
      metric_time__alien_day
  ) subq_40
  ON
    subq_28.metric_time__alien_day = subq_40.metric_time__alien_day
  GROUP BY
    COALESCE(subq_28.metric_time__alien_day, subq_40.metric_time__alien_day)
) subq_41
