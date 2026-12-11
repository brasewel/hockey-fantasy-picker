import unittest
from datetime import date
from analysis.championship.games_usage_sync import appearances, reconstruct

DAY='2026-12-10'
TODAY=date(2026,12,11)

def player(key, pos, values):
    ids=('19','22','23','25','24','26','27') if pos=='G' else ('1','2','4','8','14','32')
    return {'player': [[{'player_key':key},{'selected_position':[{'coverage_type':'date','date':DAY},{'position':pos}]}], {'player_stats':{'0':{'coverage_type':'date','date':DAY}, 'unused':0}}]}

def row(key,pos,values):
    p=player(key,pos,values)
    ids=('19','22','23','25','24','26','27') if pos=='G' else ('1','2','4','8','14','32')
    p['player'][1]['player_stats']['0']['stats']=[{'stat':{'stat_id':k,'value':v}} for k,v in zip(ids,values)]
    return p

class GamesSyncTests(unittest.TestCase):
    def setUp(self):
        self.raw=[row('a','C',['0']*6),row('b','D',['0']*6),row('c','D',['1']*6),row('d','BN',['1']*6),row('e','G',['-']*7)]
        self.base={'date':DAY,'through_date':'2026-12-09','positions':{p:{'played':v,'projected':v+10} for p,v in zip(('C','LW','RW','D','G'),(62,60,60,120,32))}}
        self.score={'date':TODAY.isoformat(),'standings':[{'team_key':'team','stats':{'29':305,'30':32}}]}
    def test_reconcile(self):
        out=reconstruct(self.base,self.score,lambda d:self.raw,'team',TODAY)
        self.assertEqual(out['positions']['C']['played'],63)
        self.assertEqual(out['positions']['D']['played'],122)
        self.assertEqual(out['projection_source'],'local_remaining_pace_estimate')
        self.assertEqual(reconstruct(out,self.score,lambda d:self.fail('duplicate fetch'),'team',TODAY),out)
    def test_mismatch(self):
        self.score['standings'][0]['stats']['29']=306
        with self.assertRaises(ValueError): reconstruct(self.base,self.score,lambda d:self.raw,'team',TODAY)
    def test_unconfirmed_cutoff(self):
        del self.base['through_date']
        with self.assertRaises(ValueError): reconstruct(self.base,self.score,lambda d:self.fail('fetch'),'team',TODAY)
    def test_duplicate(self):
        with self.assertRaises(ValueError): appearances(self.raw+self.raw,DAY)
    def test_goalie_shutout(self):
        self.assertEqual(appearances([row('g','G',['1','0','0','25','25','1','1'])],DAY)['G'],1)
    def test_wrong_date(self):
        with self.assertRaises(ValueError): appearances(self.raw,'2026-12-09')

    def test_live_yahoo_stats_shape(self):
        for record in self.raw:
            stats = record['player'][1]['player_stats']
            stats['stats'] = stats['0'].pop('stats')
        out = reconstruct(self.base, self.score, lambda d: self.raw, 'team', TODAY)
        self.assertEqual([out['positions'][p]['played'] for p in ('C','LW','RW','D','G')], [63,60,60,122,32])
