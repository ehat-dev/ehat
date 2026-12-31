test_name: test_conversion_count_with_no_group_by
test_filename: test_conversion_metrics_to_sql.py
docstring:
  Test conversion metric with no group by data flow plan rendering.
sql_engine: Redshift
---
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  COALESCE(__buys_fill_nulls_with_0, 0) AS visit_buy_conversions
FROM (
  -- Find conversions for user within the range of 7 day
  -- Select: ['__buys_fill_nulls_with_0']
  -- Select: ['__buys_fill_nulls_with_0']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    SUM(__buys_fill_nulls_with_0) AS __buys_fill_nulls_with_0
  FROM (
    -- Dedupe the fanout with mf_internal_uuid in the conversion data set
    SELECT DISTINCT
      FIRST_VALUE(subq_16.__visits) OVER (
        PARTITION BY
          subq_19."user"
          , subq_19.metric_time__day
          , subq_19.mf_internal_uuid
        ORDER BY subq_16.metric_time__day DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
      ) AS __visits
      , FIRST_VALUE(subq_16.metric_time__day) OVER (
        PARTITION BY
          subq_19."user"
          , subq_19.metric_time__day
          , subq_19.mf_internal_uuid
        ORDER BY subq_16.metric_time__day DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
      ) AS metric_time__day
      , FIRST_VALUE(subq_16."user") OVER (
        PARTITION BY
          subq_19."user"
          , subq_19.metric_time__day
          , subq_19.mf_internal_uuid
        ORDER BY subq_16.metric_time__day DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
      ) AS "user"
      , subq_19.mf_internal_uuid AS mf_internal_uuid
      , subq_19.__buys_fill_nulls_with_0 AS __buys_fill_nulls_with_0
    FROM (
      -- Read Elements From Semantic Model 'visits_source'
      -- Metric Time Dimension 'ds'
      -- Select: ['__visits', 'metric_time__day', 'user']
      -- Select: ['__visits', 'metric_time__day', 'user']
      SELECT
        DATE_TRUNC('day', ds) AS metric_time__day
        , user_id AS "user"
        , 1 AS __visits
      FROM ***************************.fct_visits visits_source_src_28000
    ) subq_16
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
    ) subq_19
    ON
      (
        subq_16."user" = subq_19."user"
      ) AND (
        (
          subq_16.metric_time__day <= subq_19.metric_time__day
        ) AND (
          subq_16.metric_time__day > DATEADD(day, -7, subq_19.metric_time__day)
        )
      )
  ) subq_20
) subq_24
