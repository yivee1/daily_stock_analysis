"""Query known market-data entitlements without claiming a quote device."""
import argparse
import json
import logging
import stat
from pathlib import Path

KNOWN = ("usQuoteBasic", "usStockQuoteLv2Totalview", "usOptionQuote", "hkStockQuoteLv2")


def market_data_permissions(quote_client):
    entries = quote_client.get_quote_permission()
    if not isinstance(entries, list):
        raise ValueError("Unexpected market data permission response")
    return {
        name: {"present": any(isinstance(entry, dict) and entry.get("name") == name
                              for entry in entries)}
        for name in KNOWN
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Path to the private Tiger properties file")
    args = parser.parse_args()
    try:
        mode = args.config.stat().st_mode
        if not stat.S_ISREG(mode) or mode & 0o077:
            raise ValueError("Configuration must be a private regular file")
    except (OSError, ValueError):
        parser.exit(2, "需要仅当前用户可读的 Tiger 配置文件。\n")

    logging.disable(logging.CRITICAL)
    try:
        from tigeropen.quote.quote_client import QuoteClient
        from tigeropen.tiger_open_config import TigerOpenClientConfig

        config = TigerOpenClientConfig(props_path=str(args.config.resolve()))
        result = market_data_permissions(QuoteClient(config, is_grab_permission=False))
    except ImportError:
        parser.exit(2, "当前 Python 环境未安装 Tiger OpenAPI SDK。\n")
    except Exception:
        parser.exit(1, "Tiger 行情权限查询失败。请在私有环境核对配置和账户授权。\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
