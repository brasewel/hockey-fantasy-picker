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


class AnalyticalStandingsTests(unittest.TestCase):
    def test_tracker_date_selects_daily(self):
        from analysis.championship.daily_standings import analytical_league, FILENAME
        daily = {'date': '2026-12-08', 'standings': []}
        self.assertIs(analytical_league({FILENAME: daily}.__getitem__, {'snapshot_date': '2026-12-08'}), daily)

    def test_different_date_preserves_weekly(self):
        from analysis.championship.daily_standings import analytical_league, FILENAME
        weekly = {'standings': []}
        data = {FILENAME: {'date': '2026-12-07'}, 'league_analysis.json': weekly}
        self.assertIs(analytical_league(data.__getitem__, {'snapshot_date': '2026-12-08'}), weekly)

    def test_scoreboard_changes_invalidate_fingerprint(self):
        from analysis.championship.daily_standings import scoreboard_fingerprint, FILENAME
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            root = Path(directory)
            before = scoreboard_fingerprint(root)
            (root / FILENAME).write_text('{}')
            self.assertNotEqual(before, scoreboard_fingerprint(root))

    def test_newer_daily_does_not_fall_back_to_weekly(self):
        data = {ds.FILENAME: {'date': '2026-12-11'}, 'league_analysis.json': {}}
        with self.assertRaisesRegex(ValueError, 'predates'):
            ds.analytical_league(data.__getitem__, {'snapshot_date': '2026-12-10'})
