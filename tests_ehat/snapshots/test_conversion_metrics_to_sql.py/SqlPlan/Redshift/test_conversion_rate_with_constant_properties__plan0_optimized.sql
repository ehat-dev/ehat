test_name: test_conversion_rate_with_constant_properties
test_filename: test_conversion_metrics_to_sql.py
docstring:
  Test conversion metric with constant properties by data flow plan rendering.
sql_engine: Redshift
---
WITH visits_by_day_and_referrer_id AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , referrer_id AS visit__referrer_id
    , SUM(1) AS __visits
  FROM ***************************.fct_visits
  GROUP BY
    DATE_TRUNC('day', ds)
    , referrer_id
)

, fct_visits_rows AS (
  -- Read Elements From Semantic Model 'visits_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , user_id AS "user"
    , session_id AS session
    , referrer_id AS visit__referrer_id
    , 1 AS __visits
  FROM ***************************.fct_visits
)

, fct_buys_with_fct_visits AS (
  -- Dedupe the fanout with mf_internal_uuid in the conversion data set
  SELECT DISTINCT
    FIRST_VALUE(fct_visits_rows.__visits) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
        , fct_buys_rows.session_id
      ORDER BY
        fct_visits_rows.metric_time__day DESC
        , fct_visits_rows.session
        , fct_visits_rows.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits
    , FIRST_VALUE(fct_visits_rows.visit__referrer_id) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
        , fct_buys_rows.session_id
      ORDER BY
        fct_visits_rows.metric_time__day DESC
        , fct_visits_rows.session
        , fct_visits_rows.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS visit__referrer_id
    , FIRST_VALUE(fct_visits_rows.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
        , fct_buys_rows.session_id
      ORDER BY
        fct_visits_rows.metric_time__day DESC
        , fct_visits_rows.session
        , fct_visits_rows.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(fct_visits_rows."user") OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
        , fct_buys_rows.session_id
      ORDER BY
        fct_visits_rows.metric_time__day DESC
        , fct_visits_rows.session
        , fct_visits_rows.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS "user"
    , FIRST_VALUE(fct_visits_rows.session) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
        , fct_buys_rows.session_id
      ORDER BY
        fct_visits_rows.metric_time__day DESC
        , fct_visits_rows.session
        , fct_visits_rows.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS session
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys AS __buys
  FROM fct_visits_rows
  INNER JOIN (
    -- Read Elements From Semantic Model 'buys_source'
    -- Metric Time Dimension 'ds'
    -- Add column with generated UUID
    SELECT
      DATE_TRUNC('day', ds) AS metric_time__day
      , user_id AS "user"
      , session_id
      , 1 AS __buys
      , CONCAT(CAST(RANDOM()*100000000 AS INT)::VARCHAR,CAST(RANDOM()*100000000 AS INT)::VARCHAR) AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits_rows."user" = fct_buys_rows."user"
    ) AND (
      fct_visits_rows.session = fct_buys_rows.session_id
    ) AND (
      (
        fct_visits_rows.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        fct_visits_rows.metric_time__day > DATEADD(day, -7, fct_buys_rows.metric_time__day)
      )
    )
)

, fct_buys_with_fct_visits_by_day_and_more AS (
  -- Find conversions for user within the range of 7 day
  SELECT
    metric_time__day
    , visit__referrer_id
    , SUM(__buys) AS __buys
  FROM fct_buys_with_fct_visits
  GROUP BY
    metric_time__day
    , visit__referrer_id
)

, visits_and_more_by_day_and_referrer_id AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(visits_by_day_and_referrer_id.metric_time__day, fct_buys_with_fct_visits_by_day_and_more.metric_time__day) AS metric_time__day
    , COALESCE(visits_by_day_and_referrer_id.visit__referrer_id, fct_buys_with_fct_visits_by_day_and_more.visit__referrer_id) AS visit__referrer_id
    , MAX(visits_by_day_and_referrer_id.__visits) AS __visits
    , MAX(fct_buys_with_fct_visits_by_day_and_more.__buys) AS __buys
  FROM visits_by_day_and_referrer_id
  FULL OUTER JOIN
    fct_buys_with_fct_visits_by_day_and_more
  ON
    (
      visits_by_day_and_referrer_id.visit__referrer_id = fct_buys_with_fct_visits_by_day_and_more.visit__referrer_id
    ) AND (
      visits_by_day_and_referrer_id.metric_time__day = fct_buys_with_fct_visits_by_day_and_more.metric_time__day
    )
  GROUP BY
    COALESCE(visits_by_day_and_referrer_id.metric_time__day, fct_buys_with_fct_visits_by_day_and_more.metric_time__day)
    , COALESCE(visits_by_day_and_referrer_id.visit__referrer_id, fct_buys_with_fct_visits_by_day_and_more.visit__referrer_id)
)

SELECT
  metric_time__day
  , visit__referrer_id
  , CAST(__buys AS DOUBLE PRECISION) / CAST(NULLIF(__visits, 0) AS DOUBLE PRECISION) AS visit_buy_conversion_rate_by_session
FROM visits_and_more_by_day_and_referrer_id
