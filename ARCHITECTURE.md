# ehat architecture

Start with the decision that needs to change. Could someone working from the method's
signature and docstring predict that it makes this decision? If the answer is unclear,
put the decision with the concept that owns it or give it a named operation.
[An example from a filter review](https://github.com/dbt-labs/metricflow/pull/1944#discussion_r2591102525)
shows why placement matters.

Follow the SQL priorities in order. Get the result right, make it fast to
execute, make it legible, then make the generator easy to change. Measure compilation
time separately from warehouse execution.

## Where a change belongs

The three Python packages in the [core distribution](pyproject.toml) have different jobs.
`ehat` can use both lower packages. `ehat_semantics` can use
`ehat_semantic_interfaces`. Reverse imports would couple reusable
definitions to their consumers.

| Decision | Start here |
| --- | --- |
| What can the manifest express? | [Semantic interfaces](ehat_semantic_interfaces/) own protocols, implementations, references, parsing, transformations and manifest validation. Keep warehouse behavior out. |
| What does this request mean? | [Query resolution](ehat_semantics/query/) resolves names and valid combinations into [specs](ehat_semantics/specs/). Use the [semantic graph](ehat_semantics/semantic_graph/) for relationships. |
| Which input metrics and groupings does each calculation need? | [Metric evaluation](ehat/metric_evaluation/) models dependencies. Share common rules across the depth-first and pass-through planners. |
| Which relational operations produce the answer? | The [dataflow builder](ehat/dataflow/builder/) constructs a graph of [nodes](ehat/dataflow/nodes/). A [dataflow optimizer](ehat/dataflow/optimizer/) rewrites that graph. |
| How does a node become SQL? | [Plan conversion](ehat/plan_conversion/to_sql_plan/) maps instances to columns, builds joins and chooses subqueries or common table expressions (CTEs). Shared expression types live in [semantics](ehat_semantics/sql/). |
| Can the SQL plan be simplified? How is it spelled on this engine? | [SQL optimizers](ehat/sql/optimizer/) rewrite SQL nodes. [Renderers](ehat/sql/render/) handle dialect syntax, quoting and parameters. |
| What do callers use? | [`EhatCompiler`](ehat/compiler.py) is the public API. It compiles queries without a client and returns [typed results](ehat/compiler_models.py). Its errors and logs must not contain values from a filter. |
| How is a request compiled or run end to end? | The [engine](ehat/engine/ehat_engine.py) coordinates parsing, planning and rendering, then passes the SQL to a caller-supplied [client](ehat/protocols/sql_client.py). Keep command lines, warehouse adapters and serving out of this repository. |

Some stages share information. For example, the builder
consults a conversion visitor to resolve a node's output, and metric evaluation uses
`PredicatePushdownState` from [node_processor.py](ehat/plan_conversion/node_processor.py).
Neither needs to run a SQL optimizer.

If a lower package needs information from a caller, pass the value it needs.
For an existing object, a small read-only protocol can describe just the relevant
property. For example, [NonAdditiveDimensionSpec](ehat_semantics/specs/non_additive_dimension_spec.py)
needs the input's time grain. It can accept the builder's object without importing
the builder, even for type checking.

## Changing the compiler

### Keep policy with its owner

For a new filter, separate three questions. Is it valid for this metric? Resolve that in
the query layer. Which rows should it affect? Place it on the correct input or output
in the plan. How should the predicate be rendered? Use the SQL expression and rendering
paths. For example, restricting a seven-day total to February still requires January
facts. A renderer cannot recover rows discarded by planning.

Use typed references and specs across these boundaries. Preserve entity paths, grain,
aliases and filter scope instead of reconstructing them from rendered names. Use a
named result when several related values travel together. For a frozen spec or cache
key, make its contents immutable too. See the
[time-window change](https://github.com/dbt-labs/metricflow/pull/1978) and the
[spec split](https://github.com/dbt-labs/metricflow/pull/1327).

### Extend a graph operation in one place

Use [ComputeMetricsNode](ehat/dataflow/nodes/compute_metrics.py) as an example.

1. Keep an operation's inputs, construction and invariants together in its node module.
   When adding a field, check `functionally_identical`, combination eligibility where
   applicable, and `with_new_parents`. Replacing parents must preserve the operation.
2. Dispatch through `accept` and the [typed visitor](ehat/dataflow/dataflow_plan_visitor.py).
   Review visitors with default handlers as well as abstract methods. A default can
   silently skip an operation.
3. Implement the SQL translation in the [subquery visitor](ehat/plan_conversion/to_sql_plan/dataflow_to_subquery.py).
   In the [CTE visitor](ehat/plan_conversion/to_sql_plan/dataflow_to_cte.py),
   route the inherited method through `_default_handler` as `visit_compute_metrics_node`
   does. Inheriting the translation alone silently bypasses CTE reuse for that node.
   Keep strategy selection in the [converter](ehat/plan_conversion/to_sql_plan/dataflow_to_sql.py)
   and join construction in the [join builder](ehat/plan_conversion/to_sql_plan/sql_join_builder.py).

### Keep optimizations independently testable

Give a rewrite an explicit eligibility check and preserve the original plan when its
preconditions cannot be proved. Register it in the [dataflow factory](ehat/dataflow/optimizer/dataflow_optimizer_factory.py)
or [SQL generation options](ehat/sql/optimizer/optimization_levels.py) for the plan it transforms.
If it only works on some engines, check a field of [SqlEngineFeatures](ehat/protocols/sql_engine_features.py), not the
name of the engine. Before an engine gets `has_tested_optimizers`, run the same queries on it with and without the
optimizers and compare the rows.
When multiple consumers share a node, gather their requirements before removing anything.
The [column pruner](ehat/sql/optimizer/column_pruning/) illustrates how to
[separate analysis from rewriting](https://github.com/dbt-labs/metricflow/pull/1501).

A new cache needs an owner, a lifetime and a key that includes every input affecting the
result. Test repeated references and different requests against the same engine. Include
a shared subgraph when measuring traversal cost.

## What CI checks

[The architecture test](tests_ehat/test_architecture.py) runs in the existing
[PR test workflow](.github/workflows/ci-ehat-unit-tests.yaml). Run it locally with
`hatch run dev-env:pytest tests_ehat/test_architecture.py`.

- Enforce the package direction above. Core packages must not import the test suites,
  `dbt` or the original MetricFlow packages.
- Metric evaluation, dataflow, plan conversion and SQL stay independent of the engine
  package.
- Metric evaluation must not import dataflow. Neither stage imports the SQL plan package.
  Plan conversion must not import metric evaluation. SQL must not import metric
  evaluation, dataflow or plan conversion.

The check reads direct Python import statements, including relative imports and imports
inside functions or `TYPE_CHECKING` blocks. Dynamic loading and transitive dependencies are outside its
scope. A passing check cannot establish that a responsibility is in the right place.

## What reviewers check

- Can you name the one decision each changed component owns? If a public contract changes,
  say so in the [changelog](CHANGELOG.md).
- Does the same request give the correct values, row count, nulls, aliases and promised
  [column order](ehat/plan_conversion/to_sql_plan/output_column_orderer.py)?
  Cover an ineligible case for a rewrite. Verify the requested optimizer actually ran.
- Put tests in the matching `tests_*` tree. For compiler changes, pair
  [result tests](tests_ehat/integration/query_output/) with
  [rendering checks](tests_ehat/query_rendering/) where SQL changes. Regenerate
  affected snapshots with `--overwrite-snapshots` and inspect the differences.
  State which engines ran and which were only rendered.
- Does the change affect what a query returns? Add a case to the
  [end-to-end tests](CONTRIBUTING.md#end-to-end-tests), which run a realistic project.
- For performance changes, compare cold and warm compilation, SQL size and execution
  on the same inputs. Report any correctness or readability tradeoffs.
