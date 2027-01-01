test_name: test_conversion_metric_with_window
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric with a window.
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

, visits_by_day AS (
  SELECT
    metric_time__day
    , SUM(__visits) AS __visits
  FROM fct_visits_rows
  WHERE metric_time__day = '2020-01-01'
  GROUP BY
    metric_time__day
)

, fct_buys_with_fct_visits AS (
  -- Number the base events of each conversion, starting with the latest one
  SELECT
    fct_visits_rows.metric_time__day AS metric_time__day
    , fct_buys_rows.__buys AS __buys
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

, buys_by_day AS (
  -- Find conversions for user within the range of 7 day
  SELECT
    metric_time__day
    , SUM(__buys) AS __buys
  FROM fct_buys_with_fct_visits
  WHERE (
    metric_time__day = '2020-01-01'
  ) AND (
    mf_internal_uuid__row_number = 1
  )
  GROUP BY
    metric_time__day
)

, visits_and_buys_by_day AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(visits_by_day.metric_time__day, buys_by_day.metric_time__day) AS metric_time__day
    , MAX(visits_by_day.__visits) AS __visits
    , MAX(buys_by_day.__buys) AS __buys
  FROM visits_by_day
  FULL OUTER JOIN
    buys_by_day
  ON
    visits_by_day.metric_time__day = buys_by_day.metric_time__day
  GROUP BY
    COALESCE(visits_by_day.metric_time__day, buys_by_day.metric_time__day)
)

SELECT
  metric_time__day
  , CAST(__buys AS DOUBLE PRECISION) / CAST(NULLIF(__visits, 0) AS DOUBLE PRECISION) AS visit_buy_conversion_rate_7days
FROM visits_and_buys_by_day
