test_name: test_conversion_metric_with_window_and_time_constraint
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric with a window, time constraint, and categorical filter.
sql_engine: Redshift
---
WITH fct_visits_rows AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , user_id AS "user"
    , referrer_id AS visit__referrer_id
    , 1 AS __visits
  FROM ***************************.fct_visits
)

, filtered_fct_visits AS (
  SELECT
    metric_time__day
    , visit__referrer_id
    , __visits AS visits
  FROM fct_visits_rows
  WHERE metric_time__day BETWEEN '2020-01-01' AND '2020-01-02'
)

, visits_by_day_and_referrer_id AS (
  SELECT
    metric_time__day
    , visit__referrer_id
    , SUM(visits) AS __visits
  FROM filtered_fct_visits
  WHERE visit__referrer_id = 'ref_id_01'
  GROUP BY
    metric_time__day
    , visit__referrer_id
)

, filtered_fct_visits_2 AS (
  SELECT
    metric_time__day
    , fct_visits_rows."user"
    , visit__referrer_id
    , __visits
  FROM fct_visits_rows
  WHERE metric_time__day BETWEEN '2020-01-01' AND '2040-12-31'
)

, fct_buys_with_fct_visits AS (
  -- Dedupe the fanout with mf_internal_uuid in the conversion data set
  SELECT DISTINCT
    FIRST_VALUE(filtered_fct_visits_2.__visits) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits_2.metric_time__day DESC
        , filtered_fct_visits_2.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits
    , FIRST_VALUE(filtered_fct_visits_2.visit__referrer_id) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits_2.metric_time__day DESC
        , filtered_fct_visits_2.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS visit__referrer_id
    , FIRST_VALUE(filtered_fct_visits_2.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits_2.metric_time__day DESC
        , filtered_fct_visits_2.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(filtered_fct_visits_2."user") OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits_2.metric_time__day DESC
        , filtered_fct_visits_2.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS "user"
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys AS __buys
  FROM filtered_fct_visits_2
  INNER JOIN (
    -- Read Elements From Semantic Model 'buys_source'
    -- Metric Time Dimension 'ds'
    -- Add column with generated UUID
    SELECT
      DATE_TRUNC('day', ds) AS metric_time__day
      , user_id AS "user"
      , 1 AS __buys
      , CONCAT(CAST(RANDOM()*100000000 AS INT)::VARCHAR,CAST(RANDOM()*100000000 AS INT)::VARCHAR) AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      filtered_fct_visits_2."user" = fct_buys_rows."user"
    ) AND (
      (
        filtered_fct_visits_2.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        filtered_fct_visits_2.metric_time__day > DATEADD(day, -7, fct_buys_rows.metric_time__day)
      )
    )
)

, fct_buys_rows_2 AS (
  -- Find conversions for user within the range of 7 day
  SELECT
    metric_time__day
    , visit__referrer_id
    , __buys AS buys
  FROM fct_buys_with_fct_visits
)

, buys_by_day_and_referrer_id AS (
  SELECT
    metric_time__day
    , visit__referrer_id
    , SUM(buys) AS __buys
  FROM fct_buys_rows_2
  WHERE (
    metric_time__day BETWEEN '2020-01-01' AND '2020-01-02'
  ) AND (
    visit__referrer_id = 'ref_id_01'
  )
  GROUP BY
    metric_time__day
    , visit__referrer_id
)

, visits_and_buys_by_day_and_referrer_id AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(visits_by_day_and_referrer_id.metric_time__day, buys_by_day_and_referrer_id.metric_time__day) AS metric_time__day
    , COALESCE(visits_by_day_and_referrer_id.visit__referrer_id, buys_by_day_and_referrer_id.visit__referrer_id) AS visit__referrer_id
    , MAX(visits_by_day_and_referrer_id.__visits) AS __visits
    , MAX(buys_by_day_and_referrer_id.__buys) AS __buys
  FROM visits_by_day_and_referrer_id
  FULL OUTER JOIN
    buys_by_day_and_referrer_id
  ON
    (
      visits_by_day_and_referrer_id.visit__referrer_id = buys_by_day_and_referrer_id.visit__referrer_id
    ) AND (
      visits_by_day_and_referrer_id.metric_time__day = buys_by_day_and_referrer_id.metric_time__day
    )
  GROUP BY
    COALESCE(visits_by_day_and_referrer_id.metric_time__day, buys_by_day_and_referrer_id.metric_time__day)
    , COALESCE(visits_by_day_and_referrer_id.visit__referrer_id, buys_by_day_and_referrer_id.visit__referrer_id)
)

SELECT
  metric_time__day
  , visit__referrer_id
  , CAST(__buys AS DOUBLE PRECISION) / CAST(NULLIF(__visits, 0) AS DOUBLE PRECISION) AS visit_buy_conversion_rate_7days
FROM visits_and_buys_by_day_and_referrer_id
