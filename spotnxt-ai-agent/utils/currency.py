# utils/currency.py

CURRENCY_SYMBOLS = {
    "USD": "$",
    "INR": "₹",
    "GBP": "£",
    "EUR": "€",
    "CAD": "C$",
    "AUD": "A$",
    "JPY": "¥",
    "AED": "AED",
    "SGD": "S$",
}

def get_currency_symbol(currency_code: str) -> str:
    """Return the symbol for a currency code, default to $."""
    if not currency_code:
        return "$"
    return CURRENCY_SYMBOLS.get(currency_code.upper(), "$")

def get_currency_multiplier(currency_code: str) -> int:
    """Return the multiplier for a currency code to get its smallest unit."""
    # Most Meta currencies use 100 (e.g., USD, INR, GBP, EUR)
    # Some currencies like JPY use 1. 
    # Reference: Meta Marketing API Currency documentation
    no_decimal_currencies = {"JPY", "KRW", "CLP", "PYG", "VND"}
    if currency_code.upper() in no_decimal_currencies:
        return 1
    return 100
