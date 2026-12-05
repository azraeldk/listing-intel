"""listing-intel: RESO-native listing intelligence.

Two stages, one model:

* ``enrich``  - photo analysis produces facts that the listing text does not state;
* ``plan``    - an anchor plan for the same stack is adapted to the target unit.

Everything is standard library only; ``pillow`` is optional and used only for
image scoring.
"""

from __future__ import annotations

__version__ = "0.1.0"

from .models import Address, Listing, Photo
from .topology import Connection, Room, Topology

__all__ = [
    "Address",
    "Connection",
    "Listing",
    "Photo",
    "Room",
    "Topology",
    "__version__",
]
