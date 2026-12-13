#!/usr/bin/env python3
"""Watcher-local connection to the existing validated currency guard.

Keep source titles/dedup keys unchanged. Only display text is annotated.
Never replace a failed API lookup with an assumed exchange rate.
"""
import pathlib
import re
import sys

# The shared helpers use script-local absolute imports; support both the
# production entry point and unittest's scripts.* module imports.
SCRIPTS = str(pathlib.Path(__file__).resolve().parent)
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import currency_krw_guard as guard

def canonical_money_words(text):
    # The shared guard already handles Korean compound numbers/ranges,
    # ISO codes, symbols, URLs, and existing KRW parentheses.
    # Extend common headline spellings here, without editing shared code.
    text = re.sub(r"(?<=\d)\s*(?P<unit>조|억|천만|백만|만)?\s*(?:미국\s*달러|미\s*달러|미화\s*달러|불)(?=$|[^가-힣]|(?:에|을|를|의|로|가|이|은|는|와|과)(?=$|[^가-힣]))",
                  lambda m: (" " + m.group("unit") if m.group("unit") else "") + " 달러", text)
    text = re.sub(r"(?i)(?<![\w.])(\d[\d,]*(?:\.\d+)?\s*(?:(?:trillion|billion|million|bn|mn)\s+)?)(?:U\.?S\.?\s+|US\s+)?dollars?\b",
                  lambda m: m.group(1).rstrip() + " USD", text)
    return text

def convert_visible(text):
    """Use shared daily quotes and return an immediately parenthesized amount."""
    return guard.enforce_text(canonical_money_words(text), hbm_mode=True).rstrip()

def title_and_basis(title):
    converted = convert_visible(title)
    title, sep, basis = converted.partition("\n환율 기준: ")
    return title, basis.strip() if sep else ""

def validate_alert(text):
    # Never rewrite or interpret opaque hyperlink identifiers as money.
    visible = guard.URL_TOKEN_RE.sub("", text)
    guard.validate_text(canonical_money_words(visible), hbm_mode=True)

def main():
    # Read-only API smoke check, not a Telegram test message.
    example = "삼성전자, 리벨리온에 2억 달러 투자한다"
    rendered = convert_visible(example)
    validate_alert(rendered)
    if "2억 달러(약 " not in rendered or "환율 기준:" not in rendered:
        raise RuntimeError("Rebellions currency formatting probe failed")
    print("rebellions_fx_live_probe_ok=true " + rendered.replace("\n", " | "))

if __name__ == "__main__":
    main()
