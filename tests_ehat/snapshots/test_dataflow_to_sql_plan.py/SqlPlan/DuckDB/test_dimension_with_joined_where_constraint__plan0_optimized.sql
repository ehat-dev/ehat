test_name: test_dimension_with_joined_where_constraint
test_filename: test_dataflow_to_sql_plan.py
docstring:
  Tests querying 2 dimensions that require a join.
sql_engine: DuckDB
---
-- Join Standard Outputs
-- Select: ['user__home_state_latest', 'listing__country_latest']
-- Constrain Output with WHERE
-- Select: ['user__home_state_latest']
-- Write to DataTable
SELECT
  users_latest_src_28000.home_state_latest AS user__home_state_latest
FROM ***************************.dim_listings_latest listings_latest_src_28000
FULL OUTER JOIN
  ***************************.dim_users_latest users_latest_src_28000
ON
  listings_latest_src_28000.user_id = users_latest_src_28000.user_id
WHERE listings_latest_src_28000.country = 'us'
GROUP BY
  users_latest_src_28000.home_state_latest
