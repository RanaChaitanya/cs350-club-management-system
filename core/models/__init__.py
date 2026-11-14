"""
Every data model from the repo lives in this package. One module per entity. 
You can import them by "from  core.models import Item"
Every added model has to be added to the list(__all__) and imported to this file
"""

from .user import User

__all__ = [
    "User",
]
