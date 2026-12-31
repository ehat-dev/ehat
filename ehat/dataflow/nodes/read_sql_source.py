from __future__ import annotations

import textwrap
from dataclasses import dataclass
from typing import Sequence

import jinja2
from ehat_semantics.dag.ehat_dag import DisplayedProperty
from ehat_semantics.dag.id_prefix import IdPrefix, StaticIdPrefix
from ehat_semantics.toolkit.visitor import VisitorOutputT
from typing_extensions import override

from ehat.dataflow.dataflow_plan import DataflowPlanNode
from ehat.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitor
from ehat.dataset.sql_dataset import SqlDataSet
from ehat_semantic_interfaces.references import SemanticModelReference


@dataclass(frozen=True, eq=False)
class ReadSqlSourceNode(DataflowPlanNode):
    """A source node where data from an SQL table or SQL query is read and output.

    Attributes:
        data_set: Dataset describing the SQL table / SQL query.
    """

    data_set: SqlDataSet

    def __post_init__(self) -> None:  # noqa: D105
        super().__post_init__()
        assert len(self.parent_nodes) == 0

    @staticmethod
    def create(  # noqa: D102
        data_set: SqlDataSet,
    ) -> ReadSqlSourceNode:
        return ReadSqlSourceNode(
            parent_nodes=(),
            data_set=data_set,
        )

    @classmethod
    def id_prefix(cls) -> IdPrefix:  # noqa: D102
        return StaticIdPrefix.DATAFLOW_NODE_READ_SQL_SOURCE_ID_PREFIX

    def accept(self, visitor: DataflowPlanNodeVisitor[VisitorOutputT]) -> VisitorOutputT:  # noqa: D102
        return visitor.visit_source_node(self)

    @override
    @property
    def _input_semantic_models(self) -> Sequence[SemanticModelReference]:
        semantic_model_reference = self.data_set.semantic_model_reference
        return (semantic_model_reference,) if semantic_model_reference is not None else ()

    def __str__(self) -> str:  # noqa: D105
        return jinja2.Template(
            textwrap.dedent(
                """\
                <{{ class_name }} data_set={{ data_set }} />
                """
            )
        ).render(class_name=self.__class__.__name__, data_set=str(self.data_set))

    @property
    def description(self) -> str:  # noqa: D102
        return f"""Read From {self.data_set}"""

    @property
    def displayed_properties(self) -> Sequence[DisplayedProperty]:  # noqa: D102
        return tuple(super().displayed_properties) + (DisplayedProperty("data_set", self.data_set),)

    def functionally_identical(self, other_node: DataflowPlanNode) -> bool:  # noqa: D102
        return isinstance(other_node, self.__class__) and other_node.data_set == self.data_set

    def with_new_parents(self, new_parent_nodes: Sequence[DataflowPlanNode]) -> ReadSqlSourceNode:  # noqa: D102
        assert len(new_parent_nodes) == 0
        return ReadSqlSourceNode.create(data_set=self.data_set)
