"""Keep a Socrata table's totals, partitions and pages on a single publication."""

from dataclasses import dataclass


class PublicationChanged(RuntimeError):
    """The whole table must be fetched again, starting with the publisher's totals."""


@dataclass
class SocrataSnapshot:
    name: str
    last_modified: str | None = None

    def observe(self, modified: str | None) -> None:
        if not modified:
            return
        if self.last_modified and self.last_modified != modified:
            raise PublicationChanged(f"{self.name} has conflicting Last-Modified dates ({self.last_modified}, {modified})")
        self.last_modified = modified
