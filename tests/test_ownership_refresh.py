import unittest
from unittest.mock import Mock
from infrastructure.ownership_refresh import reconcile_pool, synchronize_if_changed


class OwnershipRefreshTests(unittest.TestCase):
    def setUp(self):
        self.rosters = [{'team_key': str(i), 'team_name': str(i),
                         'players': [{'player_key': str(i), 'player_stats': {'stats': []}}]}
                        for i in range(10)]
        self.standings = [{'team_key': str(i)} for i in range(10)]
        self.available = [{'player_key': 'new'}, {'player_key': 'free'}]

    def reconcile(self, daily):
        return reconcile_pool(self.rosters, self.available, {}, self.standings, daily, '0')

    def test_acquisition_removed_from_pool(self):
        self.rosters[0]['players'].append({'player_key': 'new'})
        self.assertEqual(self.reconcile({'0', 'new'}), [{'player_key': 'free'}])

    def test_other_team_acquisition_removed(self):
        self.rosters[1]['players'].append({'player_key': 'new'})
        self.assertEqual(self.reconcile({'0'}), [{'player_key': 'free'}])

    def test_duplicate_ownership_rejected(self):
        self.rosters[1]['players'].append({'player_key': '0'})
        with self.assertRaises(ValueError):
            self.reconcile({'0'})

    def test_daily_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            self.reconcile({'0', 'new'})

    def test_unchanged_does_not_collect(self):
        read = Mock(return_value=[{'player_key': '0'}])
        run = Mock()
        self.assertFalse(synchronize_if_changed({'skaters': [{'player_key': '0'}], 'goalies': []}, read, run))
        run.assert_not_called()
        read.assert_called_once_with('my_roster_normalized.json')

    def test_drop_not_assumed_available(self):
        self.rosters[0]['players'] = [{'player_key': 'new'}]
        self.assertEqual(self.reconcile({'new'}), [{'player_key': 'free'}])
