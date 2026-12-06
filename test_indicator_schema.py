import unittest
from indicator_schema import normalize_world_bank

class NormalizeWorldBankTests(unittest.TestCase):
    def test_keeps_period_unit_source_and_omits_null_values(self):
        data = [{"page": 1}, [
            {"date": "2022", "value": 3.1},
            {"date": "2020", "value": None},
            {"date": "2021", "value": 2.4},
        ]]
        indicator = normalize_world_bank(data, retrieved_at="2024-01-01T00:00:00Z")
        self.assertEqual([o.period for o in indicator.observations], ["2021", "2022"])
        self.assertEqual([o.value for o in indicator.observations], [2.4, 3.1])
        self.assertEqual(indicator.unit, "%")
        self.assertEqual(indicator.source, "World Bank")
        self.assertEqual(indicator.retrieved_at, "2024-01-01T00:00:00Z")

    def test_empty_observations_are_explicit(self):
        result = normalize_world_bank([{}, [{"date": "2022", "value": None}]], retrieved_at="2024-01-01T00:00:00Z")
        self.assertEqual(result.status, "empty")
        self.assertEqual(result.observations, ())

    def test_rejects_invalid_api_shape(self):
        with self.assertRaises(ValueError):
            normalize_world_bank({"error": "bad"}, retrieved_at="now")

if __name__ == "__main__":
    unittest.main()
