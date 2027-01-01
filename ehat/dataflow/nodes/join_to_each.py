from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Tuple

from ehat_semantics.dag.ehat_dag import DisplayedProperty
from ehat_semantics.dag.id_prefix import IdPrefix, StaticIdPrefix
from ehat_semantics.specs.each_group_by import EachGroupBy
from ehat_semantics.toolkit.visitor import VisitorOutputT
from typing_extensions import override

from ehat.dataflow.dataflow_plan import DataflowPlanNode
from ehat.dataflow.dataflow_plan_visitor import DataflowPlanNodeVisitor
from ehat_semantic_interfaces.references import SemanticModelReference

logger = logging.getLogger(__name__)


@dataclass(frozen=True, eq=False)
class JoinToEachNode(DataflowPlanNode):
    """Repeat each row for each of its groups in an `EACH(order__tags.tag_name)`, and add the group.

    A row without a group is kept, and has NULL. As rows are repeated, this has to be the last step before rows are
    aggregated. Anything that matches rows, such as a conversion metric, has to see each of them once. Several of these nodes in
    a row add a group for each combination, as each of them has a group at most once for a row.

    Attributes:
        each: The groups. The parent node has to output the entity `each.rows.row_entity`.
        read_models: The models that are read to find the groups, also those for fields that are defined with an `EXISTS`.
    """

    each: EachGroupBy
    read_models: Tuple[SemanticModelReference, ...]

    def __post_init__(self) -> None:  # noqa: D105
        super().__post_init__()
        assert len(self.parent_nodes) == 1

    @staticmethod
    def create(  # noqa: D102
        parent_node: DataflowPlanNode, each: EachGroupBy, read_models: Sequence[SemanticModelReference]
    ) -> JoinToEachNode:
        return JoinToEachNode(parent_nodes=(parent_node,), each=each, read_models=tuple(read_models))

    @classmethod
    def id_prefix(cls) -> IdPrefix:  # noqa: D102
        return StaticIdPrefix.DATAFLOW_NODE_JOIN_TO_EACH_ID_PREFIX

    def accept(self, visitor: DataflowPlanNodeVisitor[VisitorOutputT]) -> VisitorOutputT:  # noqa: D102
        return visitor.visit_join_to_each_node(self)

    @override
    @property
    def _input_semantic_models(self) -> Sequence[SemanticModelReference]:
        return self.read_models

    @property
    def description(self) -> str:  # noqa: D102
        return "Join to the Groups of EACH"

    @property
    def displayed_properties(self) -> Sequence[DisplayedProperty]:  # noqa: D102
        return tuple(super().displayed_properties) + (DisplayedProperty("each", self.each),)

    @property
    def parent_node(self) -> DataflowPlanNode:  # noqa: D102
        return self.parent_nodes[0]

    def functionally_identical(self, other_node: DataflowPlanNode) -> bool:  # noqa: D102
        return isinstance(other_node, self.__class__) and other_node.each == self.each

    def with_new_parents(self, new_parent_nodes: Sequence[DataflowPlanNode]) -> JoinToEachNode:  # noqa: D102
        (parent_node,) = new_parent_nodes
        return JoinToEachNode.create(parent_node=parent_node, each=self.each, read_models=self.read_models)
