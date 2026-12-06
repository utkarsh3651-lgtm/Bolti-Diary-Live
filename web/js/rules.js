// Same fixed danger-sign rules as backend/app/rules.py, evaluated on the phone so alerts work offline.
let RULES = null;

export async function loadRules() {
  if (RULES) return RULES;
  try {
    RULES = await (await fetch('/shared/danger_rules.json')).json();
    localStorage.setItem('bolti.rules', JSON.stringify(RULES));
  } catch {
    RULES = JSON.parse(localStorage.getItem('bolti.rules') || 'null');
  }
  return RULES;
}

export function symptomLabel(code, lang = 'en') {
  const s = RULES?.symptom_codes?.[code];
  return s ? (s[lang] || s.en) : code;
}

const BP = { en: 'Blood pressure {s}/{d}', hi: 'बीपी {s}/{d}', mr: 'रक्तदाब {s}/{d}' };
const CRIT = { en: ' (very high)', hi: ' (बहुत ज़्यादा)', mr: ' (खूप जास्त)' };
const HB = { en: 'Haemoglobin {v} g/dL', hi: 'हीमोग्लोबिन {v}', mr: 'हिमोग्लोबिन {v}' };
const MUAC = { en: 'MUAC {v} cm', hi: 'MUAC {v} सेमी', mr: 'MUAC {v} सेमी' };
const each = (tpl, vars) => Object.fromEntries(Object.entries(tpl).map(([l, t]) => [l, t.replace(/\{(\w)\}/g, (_, k) => vars[k])]));

export function evaluate(fields) {
  if (!RULES) return { level: 'none', reasons: [] };
  const T = RULES.thresholds;
  const denied = new Set(fields.denied_symptoms || []);
  const symptoms = (fields.symptoms || []).filter((s) => !denied.has(s));
  const reasons = [];
  const s = Number(fields.systolic) || 0, d = Number(fields.diastolic) || 0;
  let bpHigh = false;
  if (s >= T.bp_refer_systolic || d >= T.bp_refer_diastolic) {
    bpHigh = true;
    const crit = s >= T.bp_critical_systolic || d >= T.bp_critical_diastolic;
    const text = each(BP, { s, d });
    if (crit) for (const l in text) text[l] += CRIT[l];
    reasons.push({ code: 'high_bp', level: 'refer', text });
  }
  const hb = Number(fields.hemoglobin);
  if (hb > 0 && hb < T.hb_refer_below) reasons.push({ code: 'severe_anaemia', level: 'refer', text: each(HB, { v: hb }) });
  else if (hb > 0 && hb < T.hb_watch_below) reasons.push({ code: 'anaemia', level: 'watch', text: each(HB, { v: hb }) });
  const muac = Number(fields.muac_cm);
  if (muac > 0 && muac < T.muac_refer_below_cm) reasons.push({ code: 'sam', level: 'refer', text: each(MUAC, { v: muac }) });
  else if (muac > 0 && muac < T.muac_watch_below_cm) reasons.push({ code: 'mam', level: 'watch', text: each(MUAC, { v: muac }) });
  for (const c of symptoms) if (RULES.refer_today_symptoms.includes(c)) reasons.push({ code: c, level: 'refer', text: RULES.symptom_codes[c] });
  for (const combo of RULES.combinations) {
    if (bpHigh && combo.when_bp_high_and_any.some((c) => symptoms.includes(c))) reasons.push({ code: combo.id, level: 'refer', text: combo.label });
  }
  for (const c of symptoms) {
    if (RULES.watch_symptoms.includes(c) && !reasons.some((r) => r.code === c) && !(bpHigh && ['swelling_feet', 'headache'].includes(c))) {
      reasons.push({ code: c, level: 'watch', text: RULES.symptom_codes[c] });
    }
  }
  const level = reasons.some((r) => r.level === 'refer') ? 'refer' : reasons.length ? 'watch' : 'none';
  return { level, reasons };
}

const TREND = { en: 'BP rising at 3 visits in a row: {seq}', hi: 'बीपी लगातार 3 भेंट से बढ़ रहा है: {seq}', mr: 'बीपी सलग 3 भेटींपासून वाढत आहे: {seq}' };
/** Same check as rules.bp_trend on the server: rising systolic over the last 3 readings. */
export function evaluateWithHistory(fields, history = []) {
  const risk = evaluate(fields);
  const readings = [...history, fields].filter((h) => h?.systolic).map((h) => [Number(h.systolic), Number(h.diastolic) || 0]).slice(-3);
  if (readings.length === 3) {
    const s = readings.map((r) => r[0]);
    if (s[0] < s[1] && s[1] < s[2] && s[2] - s[0] >= 10 && s[2] >= 120) {
      const seq = readings.map(([a, b]) => (b ? `${a}/${b}` : `${a}`)).join(' → ');
      risk.reasons.push({ code: 'bp_rising', level: 'watch', text: Object.fromEntries(Object.entries(TREND).map(([l, t]) => [l, t.replace('{seq}', seq)])) });
      if (risk.level === 'none') risk.level = 'watch';
    }
  }
  return risk;
}

export function setRulesForTest(r) { RULES = r; }
