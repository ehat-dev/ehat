test_name: test_conversion_metric_with_filter_not_in_group_by
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric.
sql_engine: Redshift
---
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  COALESCE(__buys_fill_nulls_with_0, 0) AS visit_buy_conversions
FROM (
  -- Constrain Output with WHERE
  -- Select: ['__buys_fill_nulls_with_0']
  -- Select: ['__buys_fill_nulls_with_0']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    SUM(buys_fill_nulls_with_0) AS __buys_fill_nulls_with_0
  FROM (
    -- Find conversions for user within the range of 7 day
    SELECT
      visit__referrer_id
      , __buys_fill_nulls_with_0 AS buys_fill_nulls_with_0
    FROM (
      -- Dedupe the fanout with mf_internal_uuid in the conversion data set
      SELECT DISTINCT
        FIRST_VALUE(subq_17.__visits) OVER (
          PARTITION BY
            subq_20."user"
            , subq_20.metric_time__day
            , subq_20.mf_internal_uuid
          ORDER BY
            subq_17.metric_time__day DESC
            , subq_17.visit__referrer_id
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS __visits
        , FIRST_VALUE(subq_17.visit__referrer_id) OVER (
          PARTITION BY
            subq_20."user"
            , subq_20.metric_time__day
            , subq_20.mf_internal_uuid
          ORDER BY
            subq_17.metric_time__day DESC
            , subq_17.visit__referrer_id
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS visit__referrer_id
        , FIRST_VALUE(subq_17.metric_time__day) OVER (
          PARTITION BY
            subq_20."user"
            , subq_20.metric_time__day
            , subq_20.mf_internal_uuid
          ORDER BY
            subq_17.metric_time__day DESC
            , subq_17.visit__referrer_id
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS metric_time__day
        , FIRST_VALUE(subq_17."user") OVER (
          PARTITION BY
            subq_20."user"
            , subq_20.metric_time__day
            , subq_20.mf_internal_uuid
          ORDER BY
            subq_17.metric_time__day DESC
            , subq_17.visit__referrer_id
          ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
        ) AS "user"
        , subq_20.mf_internal_uuid AS mf_internal_uuid
        , subq_20.__buys_fill_nulls_with_0 AS __buys_fill_nulls_with_0
      FROM (
        -- Read Elements From Semantic Model 'visits_source'
        -- Metric Time Dimension 'ds'
        -- Select: ['__visits', 'visit__referrer_id', 'metric_time__day', 'user']
        -- Select: ['__visits', 'visit__referrer_id', 'metric_time__day', 'user']
        SELECT
          DATE_TRUNC('day', ds) AS metric_time__day
          , user_id AS "user"
          , referrer_id AS visit__referrer_id
          , 1 AS __visits
        FROM ***************************.fct_visits visits_source_src_28000
      ) subq_17
      INNER JOIN (
        -- Read Elements From Semantic Model 'buys_source'
        -- Metric Time Dimension 'ds'
        -- Add column with generated UUID
        SELECT
          DATE_TRUNC('day', ds) AS metric_time__day
          , user_id AS "user"
          , 1 AS __buys_fill_nulls_with_0
          , CONCAT(CAST(RANDOM()*100000000 AS INT)::VARCHAR,CAST(RANDOM()*100000000 AS INT)::VARCHAR) AS mf_internal_uuid
        FROM ***************************.fct_buys buys_source_src_28000
      ) subq_20
      ON
        (
          subq_17."user" = subq_20."user"
        ) AND (
          (
            subq_17.metric_time__day <= subq_20.metric_time__day
          ) AND (
            subq_17.metric_time__day > DATEADD(day, -7, subq_20.metric_time__day)
          )
        )
    ) subq_21
  ) subq_22
  WHERE visit__referrer_id = 'ref_id_01'
) subq_26
