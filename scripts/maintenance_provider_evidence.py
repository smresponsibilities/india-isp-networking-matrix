"""Observe bounded official-page signals, never infer a plan or payment entitlement."""
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit
import unicodedata

BILLING = {
    ("docs.aws.amazon.com", "/awsaccountbilling/latest/aboutv2/edit-aispl-payment-method.html"): "aws-india",
    ("docs.aws.amazon.com", "/marketplace/latest/buyerguide/india-buyer-faq.html"): "aws-marketplace-india",
    ("docs.github.com", "/en/billing/how-tos/set-up-payment/india-one-time-payments"): "github-india",
    ("docs.digitalocean.com", "/platform/billing/taxes/ind"): "digitalocean-india",
}
MARKERS = {
    "upi": r"\b(?:UPI|Unified Payments Interface)\b",
    "net_banking": r"\b(?:net banking|internet banking)\b",
    "card": r"\b(?:credit|debit) cards?\b",
    "mandate": r"\b(?:e[- ]mandates?|recurring payments?|autopay)\b",
    "inr": r"\b(?:INR|Indian rupees?)\b|₹",
    "usd": r"\b(?:USD|US dollars?)\b",
    "gst": r"\b(?:GST|GSTIN|goods and services tax)\b",
    "reverse_charge": r"\breverse charge\b",
    "international_transactions": r"\binternational transactions\b",
}
BLOCK = {"p", "div", "li", "tr", "section", "article", "h1", "h2", "h3", "h4", "br", "td", "th"}
IGNORE = {"script", "style", "template", "noscript", "svg", "head", "nav", "footer", "aside"}


def provider_adapter(url):
    try:
        p = urlsplit(url)
        if p.scheme != "https" or p.netloc != p.hostname or p.query or p.fragment:
            return None
        path = p.path.rstrip("/")
        if (p.hostname, path) in BILLING:
            return "provider-billing", url
        if p.hostname == "www.airtel.in" and re.fullmatch(r"/plans/broadband(?:/[a-z0-9-]+)?", path):
            return "provider-isp", url
        if p.hostname == "www.jio.com" and (path == "/selfcare/compare-plans/fiber/prepaid" or
                re.fullmatch(r"/fiber/en-in/broadband-plans/[a-z0-9-]+", path)):
            return "provider-isp", url
    except (ValueError, TypeError):
        pass
    return None


class Visible(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ignore = []
        self.parts = []
        self.blocks = []

    def flush(self):
        value = " ".join(unicodedata.normalize("NFKC", " ".join(self.parts)).split())
        if value:
            self.blocks.append(value)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if self.ignore:
            if tag in IGNORE:
                self.ignore.append(tag)
            return
        if tag in IGNORE:
            self.flush()
            self.ignore.append(tag)
        elif tag in BLOCK:
            self.flush()

    def handle_endtag(self, tag):
        if self.ignore:
            if tag == self.ignore[-1]:
                self.ignore.pop()
            return
        if tag in BLOCK:
            self.flush()

    def handle_data(self, data):
        if not self.ignore:
            self.parts.append(data)


def parse_provider(kind, url, body):
    if provider_adapter(url) != (kind, url) or len(body) > 1024 * 1024:
        raise ValueError("Unrecognized provider source")
    parser = Visible()
    parser.feed(body.decode("utf-8", errors="strict"))
    parser.close()
    parser.flush()
    blocks = parser.blocks
    if not blocks or len(blocks) > 20000:
        raise ValueError("No bounded readable source")
    if kind == "provider-billing":
        markers = sorted(k for k, pattern in MARKERS.items()
                         if any(re.search(pattern, b, re.I) for b in blocks))
        if not markers:
            raise ValueError("No billing evidence markers")
        return {"source": BILLING[(urlsplit(url).hostname, urlsplit(url).path.rstrip("/"))],
                "markers": markers, "scope": "keyword-presence-not-payment-support"}
    prices, speeds = set(), set()
    for b in blocks:
        for m in re.finditer(r"(?:₹|Rs\.?\s*|INR\s+)\s*([0-9]{1,5}(?:,[0-9]{3})?)(?![0-9,.])", b, re.I):
            v = int(m[1].replace(",", ""))
            if 0 < v <= 100000:
                prices.add(v)
        for m in re.finditer(r"(?<![\d.])(\d{1,5})\s*(Mbps|Gbps)\b", b, re.I):
            v = int(m[1]) * (1000 if m[2].lower() == "gbps" else 1)
            if 0 < v <= 100000:
                speeds.add(v)
    if not prices or not speeds or len(prices) > 100 or len(speeds) > 100:
        raise ValueError("No bounded price and speed signals")
    return {"provider": urlsplit(url).hostname, "price_mentions_inr": sorted(prices),
            "speed_mentions_mbps": sorted(speeds),
            "gst_mentioned": any(re.search(r"\bGST\b", b, re.I) for b in blocks),
            "scope": "unpaired-page-mentions-not-plan-price-or-measurement"}
