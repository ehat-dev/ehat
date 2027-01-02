test_name: test_continuous_percentile_expr
test_filename: test_engine_specific_rendering.py
docstring:
  Tests rendering of the continuous percentile expression in a query.
sql_engine: ClickHouse
---
SELECT
  CASE WHEN COUNT(*) > 0 THEN quantileExactInclusive(0.5)(toFloat64(a.col0)) END AS col0_percentile
FROM foo.bar a
SETTINGS join_use_nulls = 1
