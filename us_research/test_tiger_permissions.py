import unittest

from tiger_permissions import market_data_permissions


class QuotePermissionTest(unittest.TestCase):
    def test_only_allowlisted_permissions_are_reported(self):
        class QuoteOnly:
            def get_quote_permission(self):
                return [{"name": "usQuoteBasic"}, {"name": "private-account-field"}]

        output = market_data_permissions(QuoteOnly())
        self.assertTrue(output["usQuoteBasic"]["present"])
        self.assertFalse(output["usOptionQuote"]["present"])
        self.assertNotIn("private-account-field", output)
