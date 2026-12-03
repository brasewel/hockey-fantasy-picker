import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import gm_pushbullet as pb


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
