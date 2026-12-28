"""SQLite archive of items."""
from datetime import datetime
from typing import Optional

from briefing.models import Item


class Store:
    """Archive of items in SQLite.

    An item is identified by (source, url). Adding the same (source, url) again
    must not create a second row: it returns the existing row id and keeps the
    highest `points` seen. The same url under a different source is a separate row.
    """

    def __init__(self, path: str = ":memory:"):
        raise NotImplementedError

    def add(self, item: Item) -> int:
        """Store the item and return its row id."""
        raise NotImplementedError

    def get(self, item_id: int) -> Optional[Item]:
        """Return the item with this row id (with `id` set), or None."""
        raise NotImplementedError

    def all(self) -> list[Item]:
        """All items, newest `published` first; items with no date come last; ties by row id ascending."""
        raise NotImplementedError

    def since(self, when: datetime) -> list[Item]:
        """Items with `published` >= `when`, newest first. Items with no date are left out."""
        raise NotImplementedError

    def count(self) -> int:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError
