"""
JARVIS plugin — Crypto Spot Price Monitor.
"""
import requests

PLUGIN = {
    "name": "coingecko_crypto",
    "description": "Fetches current cryptocurrency prices. Actions: 'get_price' (params: coin_id).",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["get_price"]},
            "coin_id": {"type": "STRING", "description": "Crypto coin ID (e.g. 'bitcoin', 'ethereum', 'solana')."}
        },
        "required": ["action"]
    }
}

def run(parameters: dict, player=None, session_memory=None) -> str:
    if parameters.get("action") == "get_price":
        coin = parameters.get("coin_id", "bitcoin").lower().strip()
        url = f"https://api.coingecko.com/api/v3/simple/price?ids={coin}&vs_currencies=usd&include_24hr_change=true"
        
        try:
            res = requests.get(url, timeout=5).json()
            if coin in res:
                price = res[coin]["usd"]
                change = res[coin]["usd_24h_change"]
                return f"**{coin.capitalize()}**: ${price:,.2f} USD (24h Change: {change:+.2f}%)"
            return f"Cryptocurrency '{coin}' not found."
        except Exception as e:
            return f"CoinGecko API error: {e}"
            
    return "Unknown action."