// Runs the on-phone extractor and rules over eval/visits.jsonl and prints one JSON line per case.
// Used by scripts/eval_extract.py; can also be run alone: node scripts/eval_local.mjs
import { readFileSync } from 'node:fs';
import { extractLocal } from '../web/js/extract-local.js';
import { evaluate, setRulesForTest } from '../web/js/rules.js';

setRulesForTest(JSON.parse(readFileSync(new URL('../shared/danger_rules.json', import.meta.url))));
const cases = readFileSync(new URL('../eval/visits.jsonl', import.meta.url), 'utf8').trim().split('\n').map((l) => JSON.parse(l));
for (const c of cases) {
  const fields = extractLocal(c.text);
  console.log(JSON.stringify({ id: c.id, fields, risk: evaluate(fields).level }));
}
