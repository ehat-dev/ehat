test_name: test_conversion_rate_with_no_group_by
test_filename: test_conversion_metrics_to_sql.py
docstring:
  Test conversion metric with no group by data flow plan rendering.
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

, overall_visits AS (
  SELECT
    SUM(__visits) AS __visits
  FROM fct_visits_rows
)

, fct_buys_with_fct_visits AS (
  -- Number the base events of each conversion, starting with the latest one
  SELECT
    fct_buys_rows.__buys AS __buys
    , ROW_NUMBER() OVER (
      PARTITION BY fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
    ) AS mf_internal_uuid__row_number
  FROM fct_visits_rows
  INNER JOIN (
    -- Read Elements From Semantic Model 'buys_source'
    -- Metric Time Dimension 'ds'
    -- Add column with generated UUID
    SELECT
      DATE_TRUNC('day', ds) AS metric_time__day
      , user_id AS "user"
      , 1 AS __buys
      , CAST(RANDOM()*100000000 AS INT)::VARCHAR || '-' || CAST(RANDOM()*100000000 AS INT)::VARCHAR || '-' || CAST(RANDOM()*100000000 AS INT)::VARCHAR AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits_rows."user" = fct_buys_rows."user"
    ) AND (
      (
        fct_visits_rows.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        fct_visits_rows.metric_time__day > DATEADD(day, -7, fct_buys_rows.metric_time__day)
      )
    )
)

, overall_buys AS (
  -- Find conversions for user within the range of 7 day
  SELECT
    SUM(__buys) AS __buys
  FROM fct_buys_with_fct_visits
  WHERE mf_internal_uuid__row_number = 1
)

SELECT
  CAST(MAX(overall_buys.__buys) AS DOUBLE PRECISION) / CAST(NULLIF(MAX(overall_visits.__visits), 0) AS DOUBLE PRECISION) AS visit_buy_conversion_rate_7days
FROM overall_visits
CROSS JOIN
  overall_buys
