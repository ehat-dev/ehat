test_name: test_conversion_metric_with_base_measure_filter
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric with a filter defined on its base_measure input.

  A filter attached at the point a metric's base input is declared (`base_measure`/`base_metric`) is distinct
  from that input's own definition-level filter, and previously was silently dropped during dataflow plan
  construction.
sql_engine: Postgres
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

, fct_visits_rows_2 AS (
  SELECT
    metric_time__day
    , visit__referrer_id
    , __visits AS visits
  FROM fct_visits_rows
)

, visits_by_day AS (
  SELECT
    metric_time__day
    , SUM(visits) AS __visits
  FROM fct_visits_rows_2
  WHERE visit__referrer_id = 'ref_id_01'
  GROUP BY
    metric_time__day
)

, fct_visits_rows_3 AS (
  SELECT
    metric_time__day
    , fct_visits_rows."user"
    , visit__referrer_id
    , __visits AS visits
  FROM fct_visits_rows
)

, filtered_fct_visits AS (
  SELECT
    metric_time__day
    , fct_visits_rows_3."user"
    , visit__referrer_id
    , visits AS __visits
  FROM fct_visits_rows_3
  WHERE visit__referrer_id = 'ref_id_01'
)

, fct_buys_with_fct_visits AS (
  -- Dedupe the fanout with mf_internal_uuid in the conversion data set
  SELECT DISTINCT
    FIRST_VALUE(filtered_fct_visits.__visits) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits.metric_time__day DESC
        , filtered_fct_visits.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS __visits
    , FIRST_VALUE(filtered_fct_visits.visit__referrer_id) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits.metric_time__day DESC
        , filtered_fct_visits.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS visit__referrer_id
    , FIRST_VALUE(filtered_fct_visits.metric_time__day) OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits.metric_time__day DESC
        , filtered_fct_visits.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day
    , FIRST_VALUE(filtered_fct_visits."user") OVER (
      PARTITION BY
        fct_buys_rows."user"
        , fct_buys_rows.metric_time__day
        , fct_buys_rows.mf_internal_uuid
      ORDER BY
        filtered_fct_visits.metric_time__day DESC
        , filtered_fct_visits.visit__referrer_id
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS "user"
    , fct_buys_rows.mf_internal_uuid AS mf_internal_uuid
    , fct_buys_rows.__buys AS __buys
  FROM filtered_fct_visits
  INNER JOIN (
    -- Read Elements From Semantic Model 'buys_source'
    -- Metric Time Dimension 'ds'
    -- Add column with generated UUID
    SELECT
      DATE_TRUNC('day', ds) AS metric_time__day
      , user_id AS "user"
      , 1 AS __buys
      , GEN_RANDOM_UUID() AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      filtered_fct_visits."user" = fct_buys_rows."user"
    ) AND (
      (
        filtered_fct_visits.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        filtered_fct_visits.metric_time__day > fct_buys_rows.metric_time__day - MAKE_INTERVAL(days => 7)
      )
    )
)

, fct_buys_with_fct_visits_by_day AS (
  -- Find conversions for user within the range of 7 day
  SELECT
    metric_time__day
    , SUM(__buys) AS __buys
  FROM fct_buys_with_fct_visits
  GROUP BY
    metric_time__day
)

, visits_and_more_by_day AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(visits_by_day.metric_time__day, fct_buys_with_fct_visits_by_day.metric_time__day) AS metric_time__day
    , MAX(visits_by_day.__visits) AS __visits
    , MAX(fct_buys_with_fct_visits_by_day.__buys) AS __buys
  FROM visits_by_day
  FULL OUTER JOIN
    fct_buys_with_fct_visits_by_day
  ON
    visits_by_day.metric_time__day = fct_buys_with_fct_visits_by_day.metric_time__day
  GROUP BY
    COALESCE(visits_by_day.metric_time__day, fct_buys_with_fct_visits_by_day.metric_time__day)
)

SELECT
  metric_time__day
  , CAST(__buys AS DOUBLE PRECISION) / CAST(NULLIF(__visits, 0) AS DOUBLE PRECISION) AS visit_buy_conversion_rate_with_base_measure_filter
FROM visits_and_more_by_day
