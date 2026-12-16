import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from maintenance_provider_evidence import provider_adapter, parse_provider
from autonomous_maintenance import Monitor

AWS = "https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/edit-aispl-payment-method.html"
ISP = "https://www.airtel.in/plans/broadband/delhi/"


class ProviderTests(unittest.TestCase):
    def test_strict_source(self):
        self.assertEqual(provider_adapter(AWS), ("provider-billing", AWS))
        for url in (AWS + "?token=x", AWS + "#foo", AWS.replace("docs.aws.amazon.com", "docs.aws.amazon.com.evil.test"),
                    "https://www.airtel.in/plans/broadband/delhi/../login", "http://www.airtel.in/plans/broadband"):
            self.assertIsNone(provider_adapter(url))

    def test_billing_not_entitlement(self):
        b = b"<p>UPI is not supported for this product. All invoices USD.</p><script>GST</script>"
        d = parse_provider("provider-billing", AWS, b)
        self.assertEqual(d["markers"], ["upi", "usd"])
        self.assertEqual(d["scope"], "keyword-presence-not-payment-support")

    def test_isp_unpaired_and_hidden(self):
        b = "<div>₹799 /m+GST</div><div>100 Mbps</div><div>₹999</div><div>1 Gbps</div><script>₹10 2 Mbps</script>".encode()
        d = parse_provider("provider-isp", ISP, b)
        self.assertEqual(d["price_mentions_inr"], [799, 999])
        self.assertEqual(d["speed_mentions_mbps"], [100, 1000])
        self.assertTrue(d["gst_mentioned"])
        self.assertNotIn("plans", d)

    def test_fail_closed_and_semantic_change(self):
        with self.assertRaises(ValueError):
            parse_provider("provider-isp", ISP, b"<p>Access denied</p>")
        replies = iter([(200, None, b"<p>UPI</p>"), (200, None, b"<div>UPI</div>"),
                        (200, None, b"<p>UPI and USD</p>")])
        m = Monitor({}, fetch=lambda *a: next(replies))
        self.assertEqual(m.get(AWS, adapter_kind="provider-billing")[0]["state"], "baseline")
        self.assertEqual(m.get(AWS, adapter_kind="provider-billing")[0]["state"], "unchanged")
        self.assertEqual(m.get(AWS, adapter_kind="provider-billing")[0]["state"], "changed-review")
