test_name: test_conversion_count_with_no_group_by
test_filename: test_conversion_metrics_to_sql.py
docstring:
  Test conversion metric with no group by data flow plan rendering.
sql_engine: ClickHouse
---
WITH fct_buys_with_fct_visits AS (
  SELECT
    fct_buys_rows.__buys_fill_nulls_with_0 AS __buys_fill_nulls_with_0
    , ROW_NUMBER() OVER (
      PARTITION BY fct_buys_rows.mf_internal_uuid
      ORDER BY toStartOfDay(fct_visits.ds) DESC
    ) AS mf_internal_uuid__row_number
  FROM ***************************.fct_visits
  INNER JOIN (
    SELECT
      toStartOfDay(ds) AS metric_time__day
      , user_id AS user
      , 1 AS __buys_fill_nulls_with_0
      , generateUUIDv4() AS mf_internal_uuid
    FROM ***************************.fct_buys
  ) fct_buys_rows
  ON
    (
      fct_visits.user_id = fct_buys_rows.user
    ) AND (
      (
        toStartOfDay(fct_visits.ds) <= fct_buys_rows.metric_time__day
      ) AND (
        toStartOfDay(fct_visits.ds) > addDays(fct_buys_rows.metric_time__day, -7)
      )
    )
)

, overall_buys_fill_nulls_with_0 AS (
  SELECT
    SUM(__buys_fill_nulls_with_0) AS __buys_fill_nulls_with_0
  FROM fct_buys_with_fct_visits
  WHERE mf_internal_uuid__row_number = 1
)

SELECT
  COALESCE(__buys_fill_nulls_with_0, 0) AS visit_buy_conversions
FROM overall_buys_fill_nulls_with_0
SETTINGS join_use_nulls = 1
