test_name: test_conversion_count_with_no_group_by
test_filename: test_conversion_metrics_to_sql.py
docstring:
  Test conversion metric with no group by data flow plan rendering.
sql_engine: BigQuery
---
WITH fct_buys_with_fct_visits AS (
  -- Number the base events of each conversion, starting with the latest one
  SELECT
    fct_buys_rows.__buys_fill_nulls_with_0 AS __buys_fill_nulls_with_0
    , ROW_NUMBER() OVER (
      PARTITION BY fct_buys_rows.mf_internal_uuid
      ORDER BY TIMESTAMP_TRUNC(fct_visits.ds, day) DESC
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
  FROM fct_buys_with_fct_visits
  WHERE mf_internal_uuid__row_number = 1
)

SELECT
  COALESCE(__buys_fill_nulls_with_0, 0) AS visit_buy_conversions
FROM overall_buys_fill_nulls_with_0
