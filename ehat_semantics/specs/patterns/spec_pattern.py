from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Iterable, Mapping, Sequence, Tuple

from ehat_semantics.model.semantics.element_filter import GroupByItemSetFilter

if TYPE_CHECKING:
    from ehat_semantics.specs.instance_spec import InstanceSpec


class SpecPattern(ABC):
    """A pattern is used to select specs from a group of candidate specs based on class-defined criteria.

    This could be named SpecFilter as well, but a filter is often used in the context of the WhereFilter.
    """

    @abstractmethod
    def match(self, candidate_specs: Iterable[InstanceSpec]) -> Sequence[InstanceSpec]:
        """Given candidate specs, return the ones that match this pattern."""
        raise NotImplementedError

    def matches_any(self, candidate_specs: Iterable[InstanceSpec]) -> bool:
        """Returns true if this spec matches any of the given specs."""
        return len(self.match(candidate_specs)) > 0

    @property
    def name_elements(self) -> Tuple[str, ...]:
        """The entities and the element in the input, e.g. `(customer, country)`.

        It's empty if this doesn't have a name that can be short for a longer one.
        """
        return ()

    def with_name_elements(self, name_elements: Tuple[str, ...]) -> SpecPattern:
        """Return the same pattern for another name."""
        return self

    def match_any_meaning(
        self, candidate_specs: Iterable[InstanceSpec], entity_name_to_roles: Mapping[str, Sequence[str]]
    ) -> Sequence[InstanceSpec]:
        """Similar to `match`, but also returns other items that could be meant. This is for the names to list in an error.

        e.g. for `customer`, that includes `order__customer`. If a `user` can have the roles `buyer` and `seller`, those are
        `buyer__country` and `seller__country` for `user__country`.
        """
        return self.match(candidate_specs)

    @property
    def element_pre_filter(self) -> GroupByItemSetFilter:
        """Returns a filter for a `LinkableElementSet` that can reduce the number of items to match.

        i.e. the filter can produce a superset of the elements that will match.
        """
        return GroupByItemSetFilter.create()
