"""Saved review tests using temporary files and the real JS callbacks."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import server


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        ledger = patch.object(server, 'LEDGER', self.root / 'test.jsonl')
        vault = patch.object(server, 'vault_dir', return_value=self.root)
        for mock in (ledger, vault):
            mock.start()
            self.addCleanup(mock.stop)

    def test_sample_and_exact_resume(self):
        for i in range(48):
            server.ledger_add(dict(dig=f'{i:012x}', insight='saved', score=[None, 3, 6, 9][i % 4]))
        sample = server.review_cards(blind=True)['sample']
        self.assertEqual(len(set(sample)), 30)
        self.assertEqual({int(k, 16) % 4 for k in sample}, set(range(4)))
        self.assertEqual(server.review_cards(sample[-1])['dig']['dig'], sample[-1])
        server.grade_dig(sample[0], 'skip')
        view = server.review_cards(sample[0], sample, True)
        self.assertEqual(view['dig']['dig'], sample[1])
        self.assertEqual(view['left'], 29)

    def test_grade_only(self):
        key = 'a' * 12
        server.ledger_add(dict(dig=key, insight='saved'))
        note = server.keep('saved', 8, 'A × B', [], [], key)
        with self.assertRaises(server.BadRequest):
            server.retry_keep('b' * 12, note.name, '')
        for _ in range(2):
            server.retry_keep(key, note.name, 'worth using')
        self.assertEqual(len(list(self.root.glob('*.md'))), 1)
        self.assertEqual(len(server.LEDGER.read_text().splitlines()), 2)
        self.assertEqual(server.ledger_state()[1][key]['why'], 'worth using')

    def test_reload_and_grading_never_generate(self):
        subprocess.run(['node', '-e', DRIVER], cwd=Path(__file__).parent, check=True)


DRIVER = r"""
const assert = require('node:assert/strict');
const source = require('fs').readFileSync('index.html', 'utf8');
const fn = name => source.match(new RegExp('^(?:async )?function '+name+'\\([^\\n]*\\{[\\s\\S]*?^}', 'm'))[0];
const storage = new Map(), calls = [];
const localStorage = {getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)};
const nodes = {}, $ = id => nodes[id] ||= {value:'reason',replaceChildren(){}};
const showCard = () => ({querySelector:$}), showInsight = ()=>{}, el=()=>{}, refreshStats=()=>{};
const toast = msg => { if(msg && !msg.startsWith('Note saved')) throw Error(msg); };
let current=null, card=0, partial=false;
const api = async (path, body) => {
 calls.push(path);
 if (path==='/api/review') return {dig:{dig:'card'+card, insight:'ok'},left:4};
 if (path==='/api/keep' && partial) return {note:'one.md',grade_saved:false};
 assert.ok(['/api/keep','/api/grade','/api/retry-keep'].includes(path),path);
 card++; return {note:'one.md'};
};
eval(['busy','doGrade','doKeep','doPile','restoreReview','rememberReview','retryKeep'].map(fn).join('\n'));
(async()=>{
 await doPile(false);
 current=null; await restoreReview();
 assert.equal(current.fromPile,true);
 await doGrade('skip',true); await doGrade('maybe'); await doKeep();
 assert.equal(current.dig,'card3');
 partial=true; await doKeep(); current=null; await restoreReview();
 assert.equal(current.keptNote,'one.md');
 await retryKeep(); assert.equal(current.dig,'card4');
 assert.equal(calls.filter(x=>x==='/api/keep').length,2);
})().catch(e=>{console.error(e);process.exitCode=1});
"""


if __name__ == '__main__':
    unittest.main()
