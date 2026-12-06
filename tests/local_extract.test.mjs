import { extractLocal, wordsToDigits } from '../web/js/extract-local.js';
import { evaluate, setRulesForTest } from '../web/js/rules.js';
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
setRulesForTest(JSON.parse(readFileSync(new URL('../shared/danger_rules.json', import.meta.url))));
const cases = [
  ['Sunita, seven months pregnant, BP 140 by 95, swelling in her feet, gave iron tablets.', { patient_name: 'Sunita', pregnancy_months: 7, systolic: 140, diastolic: 95, symptoms: ['swelling_feet'] }, 'refer'],
  ['Sunita, seven months pregnant, BP 110 by 70, no swelling, no bleeding.', { systolic: 110, symptoms: [], denied_symptoms: ['swelling_feet', 'bleeding'] }, 'none'],
  ['सुनीता सात महीने की गर्भवती, बीपी 150/100, पैरों में सूजन', { patient_name: 'सुनीता', pregnancy_months: 7, systolic: 150, diastolic: 100, symptoms: ['swelling_feet'] }, 'refer'],
  ['Meena has convulsions and high fever', { patient_name: 'Meena', symptoms: ['convulsions', 'high_fever'] }, 'refer'],
  ['Today I visited Sunita, BP one forty by ninety five', { patient_name: 'Sunita', systolic: 140, diastolic: 95 }, 'refer'],
  ['सुनीता, सात महीने, बीपी एक सौ चालीस बटा पचानवे, सूजन नहीं है, आयरन की 30 गोली दी', { systolic: 140, diastolic: 95, symptoms: [], denied_symptoms: ['swelling_feet'], medicines: [{ name: 'Iron (IFA) tablets', quantity: 30 }] }, 'refer'],
  ['रेखा आठ महिन्यांची गरोदर आहे, बीपी 120 बाय 80, खूप डोकेदुखी आहे, कॅल्शियम गोळ्या दिल्या', { patient_name: 'रेखा', pregnancy_months: 8, systolic: 120, symptoms: ['severe_headache'] }, 'refer'],
  ['शोभा, हिमोग्लोबिन साडेसहा, दम लागतो', { hemoglobin: 6.5, symptoms: ['breathlessness'] }, 'refer'],
  ['Ravi baby 9 months old weight 7.8 kg MUAC 11', { child_age_months: 9, weight_kg: 7.8, muac_cm: 11, beneficiary_type: 'child' }, 'refer'],
  ['Anita, three months pregnant, BP 112 by 72, gave 30 iron tablets, mild headache', { pregnancy_months: 3, symptoms: ['headache'], medicines: [{ name: 'Iron (IFA) tablets', quantity: 30 }] }, 'watch'],
];
let fail = 0;
for (const [note, exp, level] of cases) {
  const f = extractLocal(note); const r = evaluate(f);
  try { for (const k in exp) assert.deepEqual(f[k], exp[k], k); assert.equal(r.level, level, 'risk'); console.log('ok  ', note); }
  catch (e) { fail++; console.log('FAIL', note, '\n     ', e.message.split('\n')[0], JSON.stringify(f), r.level); }
}
assert.equal(wordsToDigits('bp one forty by ninety five'), 'bp 140 by 95');
process.exit(fail ? 1 : 0);
