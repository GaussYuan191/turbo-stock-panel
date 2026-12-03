"""Report the configuration of the locally stored Tushare credential."""

from app import secrets_store

TOKEN_ENV = "TUSHARE_TOKEN"
TOKEN_FIELD = "tushare_api_key"


def availability() -> tuple[bool, str]:
    if secrets_store.get_env_backed_secret(TOKEN_FIELD, TOKEN_ENV):
        return True, "凭据已配置"
    return False, "未配置 Tushare Token"
