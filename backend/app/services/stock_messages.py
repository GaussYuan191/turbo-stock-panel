"""个股消息由当前能力路由选中的数据源提供。"""
from app.data_providers import custom
from app.data_providers.capabilities import capability_gate
from app.services import preferences


class MessagesUnavailableError(Exception):
    pass


def get_stock_messages(symbol: str, kind: str, name: str = "") -> list[dict]:
    usable, _ = capability_gate("stock_messages")
    provider = preferences.get_stock_messages_provider()
    if not usable or not custom.provider_has_dataset(provider, "stock_messages"):
        raise MessagesUnavailableError("个股消息数据源不可用，请在设置中检查能力路由")
    return custom.get_provider(provider).get_stock_messages(symbol, kind, name)
