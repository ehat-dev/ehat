test_name: test_conversion_metric_with_window_and_time_constraint
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric with a window, time constraint, and categorical filter.
sql_engine: Redshift
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH sma_28019_cte AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , user_id AS "user"
    , referrer_id AS visit__referrer_id
    , 1 AS __visits
  FROM ***************************.fct_visits visits_source_src_28000
)

SELECT
  metric_time__day AS metric_time__day
  , visit__referrer_id AS visit__referrer_id
  , CAST(__buys AS DOUBLE PRECISION) / CAST(NULLIF(__visits, 0) AS DOUBLE PRECISION) AS visit_buy_conversion_rate_7days
FROM (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(subq_33.metric_time__day, subq_47.metric_time__day) AS metric_time__day
    , COALESCE(subq_33.visit__referrer_id, subq_47.visit__referrer_id) AS visit__referrer_id
    , MAX(subq_33.__visits) AS __visits
    , MAX(subq_47.__buys) AS __buys
  FROM (
    -- Constrain Output with WHERE
    -- Select: ['__visits', 'visit__referrer_id', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      metric_time__day
      , visit__referrer_id
      , SUM(visits) AS __visits
    FROM (
      -- Read From CTE For node_id=sma_28019
      -- Constrain Time Range to [2020-01-01T00:00:00, 2020-01-02T23:59:59]
      -- Select: ['__visits', 'visit__referrer_id', 'metric_time__day']
      SELECT
        metric_time__day
        , visit__referrer_id
        , __visits AS visits
      FROM sma_28019_cte
      WHERE metric_time__day BETWEEN '2020-01-01' AND '2020-01-02'
    ) subq_30
    WHERE visit__referrer_id = 'ref_id_01'
    GROUP BY
      metric_time__day
      , visit__referrer_id
  ) subq_33
  FULL OUTER JOIN (
    -- Constrain Output with WHERE
    -- Constrain Time Range to [2020-01-01T00:00:00, 2020-01-02T23:59:59]
    -- Select: ['__buys', 'visit__referrer_id', 'metric_time__day']
    -- Select: ['__buys', 'visit__referrer_id', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      metric_time__day
      , visit__referrer_id
      , SUM(buys) AS __buys
    FROM (
      -- Find conversions for user within the range of 7 day
      SELECT
        metric_time__day
        , visit__referrer_id
        , __buys AS buys
      FROM (
        -- Dedupe the fanout with mf_internal_uuid in the conversion data set
        SELECT DISTINCT
          FIRST_VALUE(subq_37.__visits) OVER (
            PARTITION BY
              subq_40."user"
              , subq_40.metric_time__day
              , subq_40.mf_internal_uuid
            ORDER BY
              subq_37.metric_time__day DESC
              , subq_37.visit__referrer_id
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
          ) AS __visits
          , FIRST_VALUE(subq_37.visit__referrer_id) OVER (
            PARTITION BY
              subq_40."user"
              , subq_40.metric_time__day
              , subq_40.mf_internal_uuid
            ORDER BY
              subq_37.metric_time__day DESC
              , subq_37.visit__referrer_id
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
          ) AS visit__referrer_id
          , FIRST_VALUE(subq_37.metric_time__day) OVER (
            PARTITION BY
              subq_40."user"
              , subq_40.metric_time__day
              , subq_40.mf_internal_uuid
            ORDER BY
              subq_37.metric_time__day DESC
              , subq_37.visit__referrer_id
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
          ) AS metric_time__day
          , FIRST_VALUE(subq_37."user") OVER (
            PARTITION BY
              subq_40."user"
              , subq_40.metric_time__day
              , subq_40.mf_internal_uuid
            ORDER BY
              subq_37.metric_time__day DESC
              , subq_37.visit__referrer_id
            ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
          ) AS "user"
          , subq_40.mf_internal_uuid AS mf_internal_uuid
          , subq_40.__buys AS __buys
        FROM (
          -- Read From CTE For node_id=sma_28019
          -- Constrain Time Range to [2020-01-01T00:00:00, 2040-12-31T00:00:00]
          -- Select: ['__visits', 'visit__referrer_id', 'metric_time__day', 'user']
          -- Select: ['__visits', 'visit__referrer_id', 'metric_time__day', 'user']
          SELECT
            metric_time__day
            , sma_28019_cte."user"
            , visit__referrer_id
            , __visits
          FROM sma_28019_cte
          WHERE metric_time__day BETWEEN '2020-01-01' AND '2040-12-31'
        ) subq_37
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
        ) subq_40
        ON
          (
            subq_37."user" = subq_40."user"
          ) AND (
            (
              subq_37.metric_time__day <= subq_40.metric_time__day
            ) AND (
              subq_37.metric_time__day > DATEADD(day, -7, subq_40.metric_time__day)
            )
          )
      ) subq_41
    ) subq_42
    WHERE (
      metric_time__day BETWEEN '2020-01-01' AND '2020-01-02'
    ) AND (
      visit__referrer_id = 'ref_id_01'
    )
    GROUP BY
      metric_time__day
      , visit__referrer_id
  ) subq_47
  ON
    (
      subq_33.visit__referrer_id = subq_47.visit__referrer_id
    ) AND (
      subq_33.metric_time__day = subq_47.metric_time__day
    )
  GROUP BY
    COALESCE(subq_33.metric_time__day, subq_47.metric_time__day)
    , COALESCE(subq_33.visit__referrer_id, subq_47.visit__referrer_id)
) subq_48
