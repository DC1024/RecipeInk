"""M3 providers receive a bounded public query. They have no repository."""
from typing import Protocol

from app.api.models import Capture, ModelConfig, Search, SearchResult
from app.domain.catalog import Catalog
from app.domain.recipe import Recipe


class Provider(Protocol):
    async def lookup(self, query: Search, catalog: Catalog) -> SearchResult: ...


class SearchService(Protocol):
    async def candidates(self, query: Search, config: ModelConfig | None,
                         encrypted: bytes | None) -> SearchResult: ...
    def verified_document(self, capture: Capture, actor_id: bytes) -> Recipe: ...
