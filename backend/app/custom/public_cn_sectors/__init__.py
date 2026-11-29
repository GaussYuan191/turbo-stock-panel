"""Publish the public provider's memberships through the existing extension tables."""

from app.data_providers import custom
from app.extensions.contracts import (
    BACKEND_EXTENSION_API_VERSION,
    ExtCollector,
    ExtCollectorContext,
    ExtCollectorResult,
    ExtensionContext,
)
from app.extensions.registry import BackendExtensionRegistrar
from app.services import preferences
from app.services.ext_data import ExtConfig, ExtConfigStore, ExtField, PullConfig

EXTENSION_ID = "public_cn_sectors"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
_TABLES = {
    "concept": ("public_cn_concepts", "公开概念", "所属概念"),
    "industry": ("public_cn_industries", "公开行业", "所属行业"),
}


class PublicSectorCollector(ExtCollector):
    default_mode = "snapshot"

    def __init__(self, kind: str) -> None:
        self.kind = kind
        _, self.label, self.field = _TABLES[kind]
        self.default_fields = (
            {"name": "symbol", "dtype": "string", "label": "标的代码"},
            {"name": "name", "dtype": "string", "label": "股票简称"},
            {"name": self.field, "dtype": "string", "label": self.field},
        )

    def collect(self, context: ExtCollectorContext) -> ExtCollectorResult:
        if not custom.is_custom_provider("public_cn"):
            return ExtCollectorResult(skipped_reason="A 股公开数据源未就绪")
        provider = custom.get_provider("public_cn")
        rows = tuple(
            {
                "symbol": item["symbol"],
                "name": item["name"],
                self.field: ";".join(item["memberships"]),
            }
            for item in provider.get_sector_memberships(self.kind)
        )
        return ExtCollectorResult(rows=rows, allow_empty=False)

    def config(self) -> ExtConfig:
        config_id, _, _ = _TABLES[self.kind]
        return ExtConfig(
            id=config_id,
            label=self.label,
            mode=self.default_mode,
            description=f"A 股公开数据 · 新浪{self.field}分类快照",
            fields=[ExtField(**field) for field in self.default_fields],
            symbol_map={"type": "mapped", "col": "symbol"},
            pull=PullConfig(
                url="",
                collector=config_id,
                enabled=True,
                schedule_minutes=1440,
                timeout_seconds=180,
            ),
        )


def setup(registrar: BackendExtensionRegistrar) -> None:
    for kind, (config_id, _, _) in _TABLES.items():
        registrar.register_ext_collector(config_id, PublicSectorCollector(kind))


def startup(context: ExtensionContext) -> None:
    if "public_cn" not in (
        preferences.get_daily_data_provider(),
        preferences.get_realtime_data_provider(),
    ):
        return
    store = ExtConfigStore(context.data_dir)
    for kind, (config_id, _, _) in _TABLES.items():
        if store.get(config_id) is None:
            try:
                store.create(PublicSectorCollector(kind).config())
            except FileExistsError:
                continue
