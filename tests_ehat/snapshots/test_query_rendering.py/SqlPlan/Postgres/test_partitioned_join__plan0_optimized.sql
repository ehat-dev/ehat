test_name: test_partitioned_join
test_filename: test_query_rendering.py
docstring:
  Tests converting a dataflow plan where there's a join on a partitioned dimension.
sql_engine: Postgres
---
SELECT
  dim_users.home_state AS user__home_state
  , SUM(fct_id_verifications_rows.__identity_verifications) AS identity_verifications
FROM (
  -- Read Elements From Semantic Model 'id_verifications'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds_partitioned) AS ds_partitioned__day
    , user_id AS "user"
    , 1 AS __identity_verifications
  FROM ***************************.fct_id_verifications
) fct_id_verifications_rows
LEFT OUTER JOIN
  ***************************.dim_users
ON
  (
    fct_id_verifications_rows."user" = dim_users.user_id
  ) AND (
    fct_id_verifications_rows.ds_partitioned__day = DATE_TRUNC('day', dim_users.ds_partitioned)
  )
GROUP BY
  dim_users.home_state
