import unittest

from strategy_lab.cross_section import date_splits


class CrossSectionTest(unittest.TestCase):
    def test_splits_purge_labels_and_embargo_by_session(self):
        split=date_splits(499)
        train,validation,test=(split[k] for k in ("train","validation","test"))
        self.assertLess(train[-1]+5,validation[0]-5)
        self.assertLess(validation[-1]+5,test[0]-5)
        self.assertTrue(all(b-a>=5 for a,b in zip(test,test[1:])))

    def test_short_panel_is_rejected(self):
        with self.assertRaises(ValueError):
            date_splits(140)
