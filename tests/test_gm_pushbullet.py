import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import notifications.gm_pushbullet as pb


class PushbulletTests(unittest.TestCase):
    def test_missing_token(self):
        with patch.dict(os.environ, {'PUSHBULLET_ACCESS_TOKEN': ''}):
            self.assertFalse(pb.notify({}))

    def test_duplicate(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(pb, 'STATE', Path(directory)), patch.dict(os.environ, {'PUSHBULLET_ACCESS_TOKEN': 'fake'}), patch.object(pb, 'send', return_value=True) as send:
            report = {'date': '2026-12-03'}
            self.assertTrue(pb.notify(report))
            self.assertFalse(pb.notify(report, pregame=True))
            send.assert_called_once()

    def test_failure_nonfatal(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(pb, 'STATE', Path(directory)), patch.dict(os.environ, {'PUSHBULLET_ACCESS_TOKEN': 'fake'}), patch.object(pb, 'send', side_effect=RuntimeError):
            self.assertFalse(pb.notify({'date': '2026-12-03'}))

    def test_unsafe_lineup(self):
        report = {'actions': [{'source': 'Daily lineup', 'evidence': {'changes': [{'name': 'Player'}]}}]}
        self.assertNotIn('Player', pb.message(report))

    def goalie_report(self):
        rows = [('Tarasov', 'G', 'CONFIRMED STARTER', True),
                ('Garand', 'BN', 'CONFIRMED STARTER', True),
                ('Oettinger', 'G', 'NOT EXPECTED TO START', False)]
        return {'safety': {'daily_fresh': True, 'ownership_valid': True,
                           'roster_reconciliation': {'consistent': True}},
                'actions': [{'source': 'Daily goalies', 'title': n + ': status',
                             'evidence': {'current': slot, 'starter_status': status,
                                          'externally_confirmed': confirmed,
                                          'locked': False, 'start_time': '07:00 PM'}}
                            for n, slot, status, confirmed in rows],
                'daily_goalie_review': {'daily_fresh': True, 'snapshot_stale': False,
                    'remaining_games': 141, 'best_combination': {'goalies': ['Tarasov', 'Garand']},
                    'recommendations': [{'name': n, 'action': 'PREFERRED START' if confirmed else 'MONITOR'}
                                        for n, slot, status, confirmed in rows]}}

    def test_explicit_goalie_swap(self):
        body = pb.message(self.goalie_report())
        self.assertIn('BENCH Oettinger: G -> BN', body)
        self.assertIn('START Garand: BN -> G', body)
        self.assertIn('Tarasov: KEEP at G', body)

    def test_locked_goalie_blocks_swap(self):
        report = self.goalie_report()
        report['actions'][2]['evidence']['locked'] = True
        body = pb.message(report)
        self.assertNotIn('BENCH Oettinger:', body)
        self.assertNotIn('START Garand: BN', body)

    def test_unconfirmed_or_stale_blocks_swap(self):
        for change in ('unconfirmed', 'stale', 'limit', 'unknown_outgoing'):
            report = self.goalie_report()
            if change == 'unconfirmed':
                report['actions'][1]['evidence']['externally_confirmed'] = False
            elif change == 'stale':
                report['daily_goalie_review']['snapshot_stale'] = True
            elif change == 'limit':
                report['daily_goalie_review']['remaining_games'] = 1
            else:
                report['actions'][2]['evidence']['starter_status'] = 'UNCONFIRMED'
            body = pb.message(report)
            self.assertNotIn('BENCH Oettinger:', body)
            self.assertNotIn('START Garand: BN', body)
