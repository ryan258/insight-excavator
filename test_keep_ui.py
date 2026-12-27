#!/usr/bin/env python3
"""Check actual Keep/busy callbacks in Node with fake controls and no browser."""
import os
from pathlib import Path
import shutil
import subprocess
import unittest


NODE = os.environ.get("DIGGER_TEST_NODE") or shutil.which("node")
INDEX = Path(__file__).with_name("index.html")
DRIVER = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const scenario = process.argv[2];
const busy = source.match(/^function busy\(v\) \{[\s\S]*?^\}/m)?.[0];
const keep = source.match(/^async function doKeep\(\) \{[\s\S]*?^\}/m)?.[0];
assert.ok(busy && keep, 'actual busy/doKeep callbacks must be available');

const ids = ['retryKeep', 'dig', 'save', 'why', 'keep', 'maybe', 'skip', 'chain', 'filter'];
const controls = Object.fromEntries(ids.map(id => [id, {
  disabled: false, textContent: id === 'keep' ? 'Keep (K)' : '', title: '',
  value: id === 'why' ? 'A useful reason.' : '',
}]));
const current = {insight: 'Preserve this exact insight.', score: 9, pair: 'A × B',
                 files: ['a.txt', 'b.txt'], tags: ['essays'], dig: 'abcdef123456', graded: false};
const response = {ok: true, note: 'synthetic-saved-note.md'};
if (scenario === 'partial') Object.assign(response, {
  grade_saved: false, warning: 'Note saved, but Keep grade and reason were not recorded.',
});
const requests = [];
let calls = 0, stats = 0, message = '';
const context = vm.createContext({
  current, rememberReview: () => {},
  $: id => controls[id],
  toast: text => { message = text; },
  refreshStats: () => { stats++; },
  api: async (path, body) => {
    calls++;
    requests.push(JSON.parse(JSON.stringify(body)));
    assert.equal(path, '/api/keep');
    assert.equal(body.insight, current.insight);
    assert.equal(body.dig, 'abcdef123456');
    assert.deepEqual([...body.files], ['a.txt', 'b.txt']);
    assert.equal(body.why, 'A useful reason.');
    if (scenario === 'request-failure' || (scenario === 'retry' && calls === 1))
      throw Error('Synthetic request failure');
    return response;
  },
});
vm.runInContext(busy + '\n' + keep, context);
(async () => {
  await context.doKeep();
  assert.equal(calls, 1, 'no automatic retry or second note creation');
  assert.equal(current.insight, 'Preserve this exact insight.');
  for (const id of ['dig', 'save', 'chain', 'filter'])
    assert.equal(controls[id].disabled, false, id + ' should remain usable');
  if (scenario === 'request-failure' || scenario === 'retry') {
    assert.equal(current.graded, false);
    assert.equal(controls.keep.textContent, 'Keep (K)');
    assert.equal(controls.keep.title, '');
    assert.equal(message, 'Synthetic request failure');
    assert.equal(stats, 0);
    for (const id of ['why', 'keep', 'maybe', 'skip']) assert.equal(controls[id].disabled, false);
    if (scenario === 'retry') {
      const expected = {insight: 'Preserve this exact insight.', score: 9, pair: 'A × B',
                        tags: ['essays'], files: ['a.txt', 'b.txt'], dig: 'abcdef123456',
                        why: 'A useful reason.'};
      assert.deepEqual(requests, [expected]);
      assert.equal(controls.why.value, expected.why, 'failure preserves the typed reason');
      assert.equal(current.keptNote, undefined, 'failed request does not claim a saved note');
      await new Promise(setImmediate);
      assert.equal(calls, 1, 'settling the failure must not trigger an automatic retry');
      await context.doKeep(); // A second, explicit user action, not an automatic retry.
      assert.equal(calls, 2);
      assert.deepEqual(requests, [expected, expected], 'explicit retry retains the entire payload');
      assert.equal(current.insight, expected.insight);
      assert.equal(controls.why.value, expected.why);
      assert.equal(current.graded, true);
      assert.equal(current.keptNote, response.note);
      assert.equal(controls.keep.textContent, 'Kept ✓');
      assert.equal(controls.keep.title, response.note);
      assert.equal(stats, 1, 'only the successful retry refreshes stats');
      assert.equal(message, '', 'explicit retry clears the previous failure notice');
      for (const id of ['why', 'keep', 'maybe', 'skip']) assert.equal(controls[id].disabled, true);
      for (const id of ['dig', 'save', 'chain', 'filter']) assert.equal(controls[id].disabled, false);
    }
  } else {
    assert.equal(controls.keep.title, response.note);
    assert.equal(stats, 1);
    for (const id of ['why', 'keep', 'maybe', 'skip']) assert.equal(controls[id].disabled, true);
    if (scenario === 'partial') {
        assert.equal(current.graded, false, 'a saved note is not a persisted grade');
      assert.equal(controls.keep.textContent, 'Note saved; grade not recorded');
      assert.equal(message, response.warning);
    } else {
      assert.equal(current.graded, true);
      assert.equal(controls.keep.textContent, 'Kept ✓');
      assert.equal(message, '');
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
"""


@unittest.skipUnless(NODE, "Keep callback checks require an existing Node executable")
class KeepUIChecks(unittest.TestCase):
    def check_callback(self, scenario):
        result = subprocess.run(
            [NODE, "-e", DRIVER, str(INDEX), scenario],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_normal_keep_preserves_success_and_locks_grade_controls(self):
        self.check_callback("normal")

    def test_partial_keep_warns_without_claiming_a_grade_or_enabling_duplicates(self):
        self.check_callback("partial")

    def test_request_failure_preserves_the_card_and_allows_a_deliberate_retry(self):
        self.check_callback("request-failure")

    def test_request_failure_then_deliberate_retry_succeeds(self):
        self.check_callback("retry")


if __name__ == "__main__":
    unittest.main()
