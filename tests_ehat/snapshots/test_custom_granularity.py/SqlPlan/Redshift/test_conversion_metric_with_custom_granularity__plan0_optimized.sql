test_name: test_conversion_metric_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: Redshift
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH jcg_2_cte AS (
  -- Metric Time Dimension 'ds'
  -- Join to Custom Granularity Dataset
  SELECT
    subq_20.ds__day AS metric_time__day
    , subq_20."user" AS "user"
    , subq_20.__visits AS __visits
    , subq_21.alien_day AS metric_time__alien_day
  FROM (
    -- Read Elements From Semantic Model 'visits_source'
    SELECT
      1 AS __visits
      , DATE_TRUNC('day', ds) AS ds__day
      , user_id AS "user"
    FROM ***************************.fct_visits visits_source_src_28000
  ) subq_20
  LEFT OUTER JOIN
    ***************************.mf_time_spine subq_21
  ON
    subq_20.ds__day = subq_21.ds
)

SELECT
  metric_time__alien_day AS metric_time__alien_day
  , CAST(__buys AS DOUBLE PRECISION) / CAST(NULLIF(__visits, 0) AS DOUBLE PRECISION) AS visit_buy_conversion_rate_7days
FROM (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(subq_25.metric_time__alien_day, subq_36.metric_time__alien_day) AS metric_time__alien_day
    , MAX(subq_25.__visits) AS __visits
    , MAX(subq_36.__buys) AS __buys
  FROM (
    -- Read From CTE For node_id=jcg_2
    -- Select: ['__visits', 'metric_time__alien_day']
    -- Select: ['__visits', 'metric_time__alien_day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      metric_time__alien_day
      , SUM(__visits) AS __visits
    FROM jcg_2_cte
    GROUP BY
      metric_time__alien_day
  ) subq_25
  FULL OUTER JOIN (
    -- Find conversions for user within the range of 7 day
    -- Select: ['__buys', 'metric_time__alien_day']
    -- Select: ['__buys', 'metric_time__alien_day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      metric_time__alien_day
      , SUM(__buys) AS __buys
    FROM (
      -- Dedupe the fanout with mf_internal_uuid in the conversion data set
      SELECT DISTINCT
        FIRST_VALUE(jcg_2_cte.__visits) OVER (
          PARTITION BY
            subq_31."user"
            , subq_31.metric_time__day
            , subq_31.mf_internal_uuid
          ORDER BY jcg_2_cte.metric_time__day DESC
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS __visits
        , FIRST_VALUE(jcg_2_cte.metric_time__alien_day) OVER (
          PARTITION BY
            subq_31."user"
            , subq_31.metric_time__day
            , subq_31.mf_internal_uuid
          ORDER BY jcg_2_cte.metric_time__day DESC
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS metric_time__alien_day
        , FIRST_VALUE(jcg_2_cte.metric_time__day) OVER (
          PARTITION BY
            subq_31."user"
            , subq_31.metric_time__day
            , subq_31.mf_internal_uuid
          ORDER BY jcg_2_cte.metric_time__day DESC
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS metric_time__day
        , FIRST_VALUE(jcg_2_cte."user") OVER (
          PARTITION BY
            subq_31."user"
            , subq_31.metric_time__day
            , subq_31.mf_internal_uuid
          ORDER BY jcg_2_cte.metric_time__day DESC
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS "user"
        , subq_31.mf_internal_uuid AS mf_internal_uuid
        , subq_31.__buys AS __buys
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
      ) subq_31
      ON
        (
          jcg_2_cte."user" = subq_31."user"
        ) AND (
          (
            jcg_2_cte.metric_time__day <= subq_31.metric_time__day
          ) AND (
            jcg_2_cte.metric_time__day > DATEADD(day, -7, subq_31.metric_time__day)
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
