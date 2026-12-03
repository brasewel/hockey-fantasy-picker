import unittest
from datetime import datetime
from unittest.mock import patch
import analysis.championship.daily_standings as ds

class DailyStandingsTests(unittest.TestCase):
    def test_scoreboard_rank_ties(self):
        mine = {'total_roto_points': 84}
        snapshot = {'date': '2026-12-03', 'generated_at': '2026-12-03T08:00:00-05:00', 'my_team': mine, 'standings': [mine, {'total_roto_points':84}, {'total_roto_points':82}], 'category_opportunities': []}
        self.assertEqual(ds.summary(snapshot)['rank'], 1)

    def test_same_day_reused(self):
        today = datetime.now(ds.EASTERN).date().isoformat()
        with patch('infrastructure.refresh.read', return_value={'date': today}), patch('infrastructure.refresh.write') as write:
            self.assertEqual(ds.collect_once()['date'], today)
            write.assert_not_called()

    def test_duplicate_teams_rejected(self):
        with patch.object(ds, 'get_league_data', return_value=[{'team_key':'same'}]*10), patch.object(ds, 'calculate_roto_points', side_effect=lambda x:x):
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                ds.build_snapshot({}, datetime.now(ds.EASTERN))
