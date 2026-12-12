// Same fixed danger-sign rules as backend/app/rules.py and childcare.py, evaluated on the phone so alerts work offline.
// tests/test_rules_parity.py runs both implementations on the same cases and fails if they ever disagree.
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

const BP = { en: 'Blood pressure {s}/{d}', hi: 'बीपी {s}/{d}', mr: 'रक्तदाब {s}/{d}', bn: 'রক্তচাপ {s}/{d}', te: 'రక్తపోటు {s}/{d}' };
const CRIT = { en: ' (very high)', hi: ' (बहुत ज़्यादा)', mr: ' (खूप जास्त)', bn: ' (অনেক বেশি)', te: ' (చాలా ఎక్కువ)' };
const HB = { en: 'Haemoglobin {v} g/dL', hi: 'हीमोग्लोबिन {v}', mr: 'हिमोग्लोबिन {v}', bn: 'হিমোগ্লোবিন {v}', te: 'హిమోగ్లోబిన్ {v}' };
const MUAC = { en: 'MUAC {v} cm', hi: 'MUAC {v} सेमी', mr: 'MUAC {v} सेमी', bn: 'MUAC {v} সেমি', te: 'MUAC {v} సెం.మీ' };
const BW = { en: 'Birth weight {v} kg', hi: 'जन्म के समय वज़न {v} किलो', mr: 'जन्मावेळी वजन {v} किलो', bn: 'জন্মের ওজন {v} কেজি', te: 'పుట్టినప్పటి బరువు {v} కిలోలు' };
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
  const bw = Number(fields.birth_weight_kg);
  if (bw > 0 && bw < T.birth_weight_refer_below_kg) reasons.push({ code: 'very_low_birth_weight', level: 'refer', text: each(BW, { v: bw }) });
  else if (bw > 0 && bw < T.birth_weight_watch_below_kg) reasons.push({ code: 'low_birth_weight', level: 'watch', text: each(BW, { v: bw }) });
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

const TREND = {
  en: 'BP rising at 3 visits in a row: {seq}', hi: 'बीपी लगातार 3 भेंट से बढ़ रहा है: {seq}', mr: 'बीपी सलग 3 भेटींपासून वाढत आहे: {seq}',
  bn: 'রক্তচাপ টানা 3টি ভিজিটে বাড়ছে: {seq}', te: 'రక్తపోటు వరుసగా 3 సందర్శనలలో పెరుగుతోంది: {seq}',
};

// Child weight checks. Same numbers as childcare.py: a drop of 0.3 kg, or under 0.2 kg gained in 3+ weeks for an infant.
const WEIGHT_DROP_KG = 0.3, MIN_GAIN_KG = 0.2, INFANT_MONTHS = 12;
const day = (v) => (v ? Date.parse(String(v).slice(0, 10)) : NaN);
const g = (n) => String(Number(n)); // 6 -> "6", 5.6 -> "5.6", like Python's :g for these values

export function growthFlags(history, fields, ageMonths) {
  const readings = history.filter((h) => h?.weight_kg && !Number.isNaN(day(h.at))).map((h) => [day(h.at), Number(h.weight_kg)]);
  if (fields?.weight_kg) readings.push([Number.isNaN(day(fields.at)) ? day(new Date().toISOString()) : day(fields.at), Number(fields.weight_kg)]);
  if (readings.length < 2) return [];
  const [[d0, w0], [d1, w1]] = readings.slice(-2);
  const days = Math.round((d1 - d0) / 86400000);
  if (Math.round((w0 - w1) * 1000) / 1000 >= WEIGHT_DROP_KG) {
    const drop = (w0 - w1).toFixed(1);
    return [{ code: 'weight_loss', level: 'watch', text: {
      en: `Weight down ${drop} kg since the last visit (${g(w0)} → ${g(w1)} kg)`,
      hi: `पिछली भेंट से वज़न ${drop} किलो कम (${g(w0)} → ${g(w1)} किलो)`,
      mr: `मागील भेटीपासून वजन ${drop} किलो कमी (${g(w0)} → ${g(w1)} किलो)`,
      bn: `আগের ভিজিট থেকে ওজন ${drop} কেজি কমেছে (${g(w0)} → ${g(w1)} কেজি)`,
      te: `గత సందర్శన నుండి బరువు ${drop} కిలోలు తగ్గింది (${g(w0)} → ${g(w1)} కిలోలు)` } }];
  }
  if (ageMonths != null && ageMonths < INFANT_MONTHS && days >= 21 && Math.round((w1 - w0) * 1000) / 1000 < MIN_GAIN_KG) {
    return [{ code: 'growth_faltering', level: 'watch', text: {
      en: `Little weight gain in ${days} days (${g(w0)} → ${g(w1)} kg)`,
      hi: `${days} दिन में वज़न लगभग नहीं बढ़ा (${g(w0)} → ${g(w1)} किलो)`,
      mr: `${days} दिवसांत वजन फारसे वाढले नाही (${g(w0)} → ${g(w1)} किलो)`,
      bn: `${days} দিনে ওজন প্রায় বাড়েনি (${g(w0)} → ${g(w1)} কেজি)`,
      te: `${days} రోజుల్లో బరువు పెద్దగా పెరగలేదు (${g(w0)} → ${g(w1)} కిలోలు)` } }];
  }
  return [];
}

/** Same checks as rules.evaluate_with_history on the server: rising BP, and for a child, weight loss or no gain. */
export function evaluateWithHistory(fields, history = [], kind = null, ageMonths = null) {
  const risk = evaluate(fields);
  const readings = [...history, fields].filter((h) => h?.systolic).map((h) => [Number(h.systolic), Number(h.diastolic) || 0]).slice(-3);
  if (readings.length === 3) {
    const s = readings.map((r) => r[0]);
    if (s[0] < s[1] && s[1] < s[2] && s[2] - s[0] >= 10 && s[2] >= 120) {
      const seq = readings.map(([a, b]) => (b ? `${a}/${b}` : `${a}`)).join(' → ');
      risk.reasons.push({ code: 'bp_rising', level: 'watch', text: Object.fromEntries(Object.entries(TREND).map(([l, t]) => [l, t.replace('{seq}', seq)])) });
    }
  }
  if (kind === 'child' || kind === 'newborn') risk.reasons.push(...growthFlags(history, fields, ageMonths));
  if (risk.level === 'none' && risk.reasons.length) risk.level = 'watch';
  return risk;
}

export function setRulesForTest(r) { RULES = r; }
