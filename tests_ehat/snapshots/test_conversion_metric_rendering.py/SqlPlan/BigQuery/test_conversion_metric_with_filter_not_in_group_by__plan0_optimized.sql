test_name: test_conversion_metric_with_filter_not_in_group_by
test_filename: test_conversion_metric_rendering.py
docstring:
  Test rendering a query against a conversion metric.
sql_engine: BigQuery
---
WITH fct_visits_with_fct_buys AS (
  -- Number the base events of each conversion, starting with the latest one
  SELECT
    fct_visits.referrer_id AS visit__referrer_id
    , fct_buys_rows.__buys_fill_nulls_with_0 AS __buys_fill_nulls_with_0
    , ROW_NUMBER() OVER (
      PARTITION BY fct_buys_rows.mf_internal_uuid
      ORDER BY
        TIMESTAMP_TRUNC(fct_visits.ds, day) DESC
        , fct_visits.referrer_id
    ) AS mf_internal_uuid__row_number
  FROM ***************************.fct_visits
  INNER JOIN (
    -- Read Elements From Semantic Model 'buys_source'
    -- Metric Time Dimension 'ds'
    -- Add column with generated UUID
    SELECT
      TIMESTAMP_TRUNC(ds, day) AS metric_time__day
      , user_id AS user
      , 1 AS __buys_fill_nulls_with_0
      , GENERATE_UUID() AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits.user_id = fct_buys_rows.user
    ) AND (
      (
        TIMESTAMP_TRUNC(fct_visits.ds, day) <= fct_buys_rows.metric_time__day
      ) AND (
        TIMESTAMP_TRUNC(fct_visits.ds, day) > DATE_SUB(CAST(fct_buys_rows.metric_time__day AS DATETIME), INTERVAL 7 day)
      )
    )
)

, overall_buys_fill_nulls_with_0 AS (
  -- Find conversions for user within the range of 7 day
  SELECT
    SUM(__buys_fill_nulls_with_0) AS __buys_fill_nulls_with_0
  FROM fct_visits_with_fct_buys
  WHERE (
    visit__referrer_id = 'ref_id_01'
  ) AND (
    mf_internal_uuid__row_number = 1
  )
)

SELECT
  COALESCE(__buys_fill_nulls_with_0, 0) AS visit_buy_conversions
FROM overall_buys_fill_nulls_with_0
