"""M2 pure rendering inputs. No access to current recipes, network or sessions."""
from collections.abc import Iterator
from typing import Protocol

from app.api.models import BrowserPage
from app.display.snapshot import SnapshotItem, SnapshotPlan
from app.domain.catalog import Catalog
from app.domain.display import DeviceProfile, PageOptions
from app.domain.recipe import Contract, Issue, Positive


class Measurement(Contract):
    plan: SnapshotPlan | None
    issues: tuple[Issue, ...]
    can_save: bool


class Renderer(Protocol):
    def measure(self, items: tuple[SnapshotItem, ...], options: PageOptions,
                profile: DeviceProfile, language: str, catalog: Catalog) -> Measurement: ...
    def png(self, plan: SnapshotPlan, items: tuple[SnapshotItem, ...], page: Positive) -> bytes: ...
    def html_pages(self, plan: SnapshotPlan,
                   items: tuple[SnapshotItem, ...]) -> Iterator[BrowserPage]: ...
