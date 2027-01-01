test_name: test_conversion_rate_with_no_group_by
test_filename: test_conversion_metrics_to_sql.py
docstring:
  Test conversion metric with no group by data flow plan rendering.
sql_engine: ClickHouse
---
WITH fct_visits_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , user_id AS user
    , 1 AS __visits
  FROM ***************************.fct_visits
)

, overall_visits AS (
  SELECT
    SUM(__visits) AS __visits
  FROM fct_visits_rows
)

, fct_buys_with_fct_visits AS (
  SELECT
    fct_buys_rows.__buys AS __buys
    , ROW_NUMBER() OVER (
      PARTITION BY fct_buys_rows.mf_internal_uuid
      ORDER BY fct_visits_rows.metric_time__day DESC
    ) AS mf_internal_uuid__row_number
  FROM fct_visits_rows
  INNER JOIN (
    SELECT
      toStartOfDay(ds) AS metric_time__day
      , user_id AS user
      , 1 AS __buys
      , generateUUIDv4() AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits_rows.user = fct_buys_rows.user
    ) AND (
      (
        fct_visits_rows.metric_time__day <= fct_buys_rows.metric_time__day
      ) AND (
        fct_visits_rows.metric_time__day > addDays(fct_buys_rows.metric_time__day, -7)
      )
    )
)

, overall_buys AS (
  SELECT
    SUM(__buys) AS __buys
  FROM fct_buys_with_fct_visits
  WHERE mf_internal_uuid__row_number = 1
)

SELECT
  CAST(MAX(overall_buys.__buys) AS Nullable(Float64)) / CAST(NULLIF(MAX(overall_visits.__visits), 0) AS Nullable(Float64)) AS visit_buy_conversion_rate_7days
FROM overall_visits
CROSS JOIN
  overall_buys
SETTINGS join_use_nulls = 1
