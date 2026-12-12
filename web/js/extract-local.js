// Offline / no-key extraction. Deterministic and conservative: it fills only what it can read with
// confidence. Gemini (via the ADK agent) is used whenever the server is reachable and configured.

const EN_UNITS = { zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19 };
const EN_TENS = { twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90 };
const HI = { 'एक': 1, 'दो': 2, 'तीन': 3, 'चार': 4, 'पांच': 5, 'पाँच': 5, 'छह': 6, 'छः': 6, 'छे': 6, 'सात': 7, 'आठ': 8, 'नौ': 9, 'दस': 10, 'ग्यारह': 11, 'बारह': 12, 'तेरह': 13, 'चौदह': 14, 'पंद्रह': 15, 'सोलह': 16, 'सत्रह': 17, 'अठारह': 18, 'उन्नीस': 19, 'बीस': 20, 'पच्चीस': 25, 'तीस': 30, 'पैंतीस': 35, 'चालीस': 40, 'पैंतालीस': 45, 'पचास': 50, 'पचपन': 55, 'साठ': 60, 'पैंसठ': 65, 'सत्तर': 70, 'पचहत्तर': 75, 'अस्सी': 80, 'पचासी': 85, 'नब्बे': 90, 'पचानवे': 95, 'पंचानवे': 95,
  // Marathi
  'दोन': 2, 'पाच': 5, 'सहा': 6, 'नऊ': 9, 'दहा': 10, 'अकरा': 11, 'बारा': 12, 'पंधरा': 15, 'वीस': 20, 'पंचवीस': 25, 'चाळीस': 40, 'पन्नास': 50, 'पंचावन्न': 55, 'पासष्ट': 65, 'पंचाहत्तर': 75, 'ऐंशी': 80, 'पंच्याऐंशी': 85, 'नव्वद': 90, 'पंच्याण्णव': 95 };
const HUNDRED = new Set(['hundred', 'सौ', 'शंभर']);

/** "one forty by ninety five" -> "140 by 95"; "एक सौ चालीस" -> "140"; "साडेसहा" -> "6.5"; "एकशे चाळीस" -> "140" */
export function wordsToDigits(text) {
  const tokens = text.replace(/एकशे/g, 'एक सौ ').split(/(\s+)/);
  const out = [];
  let run = null; // {value, current, words}
  const flush = () => { if (run) { out.push(String(run.value + run.current) + (run.ws || '')); run = null; } };
  for (let i = 0; i < tokens.length; i++) {
    const raw = tokens[i];
    if (/^\s+$/.test(raw)) { if (run) run.ws = raw; else out.push(raw); continue; }
    let tok = raw.toLowerCase().replace(/[,.।]/g, '');
    let half = 0;
    const halfPrefix = ['साढ़े', 'साढे', 'साडे'].find((p) => tok.startsWith(p) && tok.length > p.length);
    if (halfPrefix) { half = 0.5; tok = tok.slice(halfPrefix.length); }
    const n = EN_UNITS[tok] ?? EN_TENS[tok] ?? HI[tok];
    if (n !== undefined) {
      if (!run) run = { value: 0, current: 0 };
      // "one forty": a unit followed by tens means hundreds (spoken BP)
      if (run.current > 0 && run.current < 10 && n >= 20 && EN_TENS[tok] !== undefined) { run.value += run.current * 100; run.current = n; }
      else if (run.current >= 20 && n < 10) run.current += n;
      else if (run.current > 0) { flush(); run = { value: 0, current: n }; }
      else run.current = n;
      if (run) run.ws = '';
      if (half) { run.current += half; flush(); }
      if (/[,.।]$/.test(raw)) { flush(); out.push(raw.slice(-1)); }
      continue;
    }
    if (HUNDRED.has(tok) && run) { run.value += (run.current || 1) * 100; run.current = 0; continue; }
    if (tok === 'and' && run && run.value >= 100) continue;
    flush();
    out.push(raw);
  }
  flush();
  return out.join('').replace(/ {2,}/g, ' ');
}

const SYMPTOMS = {
  swelling_face_hands: /(swell\w*|सूजन|सूज|sujan|soojan)[^,]{0,25}(face|hand|चेहर|हाथ|हात)|(face|hand|चेहर|हाथ|हात)\S*[^,]{0,20}(swell\w*|सूजन|सूज|sujan)/,
  swelling_feet: /swell\w*|सूजन|सूज(?![ऀ-ॿ])|sujan|soojan/,
  headache: /headache|head ache|head pain|सिर ?दर्द|सिरदर्द|sir dard|डोकेदुखी|डोकं दुख|डोके दुख/,
  blurred_vision: /blur\w*|vision|धुंधला|धुंधल|dhundhla|अंधुक|आँखों के आगे अंधेरा|दिखाई कम|डोळ्यांपुढे अंधारी|डोळ्यां ?समोर अंधारी/,
  bleeding: /bleed\w*|blood (coming|loss)|खून आ|खून जा|ब्लीडिंग|रक्तस्राव|रक्तस्त्राव|khoon/,
  convulsions: /convuls\w*|fits?\b|seizure|दौरा|दौरे|झटके|आकडी|फिट/,
  fever: /fever|बुखार|bukhar|ताप/,
  severe_abdominal_pain: /(severe|bahut|tez|तेज़|तेज|बहुत|खूप|तीव्र)[^,]{0,15}(abdominal|stomach|belly|pet|पेट|पोट)[^,]{0,10}(pain|dard|दर्द|दुख|वेदना)|(abdominal|stomach) pain/,
  reduced_fetal_movement: /baby (not|less|isn't|is not) mov\w*|(less|reduced|no) (fetal|foetal|baby) movement|बच्चा (कम )?(नहीं )?हिल|हलचल कम|हालचाल कमी|बाळ हलत नाही|(baby|child) (is )?(not|barely) moving/,
  leaking_fluid: /leak\w*|water (broke|break)|पानी (आ|गिर|जा)|पाणी (गेल|जात)/,
  breathlessness: /breathless\w*|short(ness)? of breath|सांस फूल|साँस फूल|सांस लेने में|दम लाग|दम फूल|दम फुल|धाप/,
  vomiting: /vomit\w*|उल्टी|उलटी|उल्टियां|उलट्या|ulti/,
  weakness: /weak\w*|tired\w*|कमज़ोरी|कमजोरी|अशक्त|थकवा/,
  dizziness: /dizz\w*|चक्कर|chakkar/,
  diarrhoea: /diarr?h?o?ea|loose motion|दस्त|जुलाब|julab/,
  cough: /cough|खांसी|खाँसी|खोकला/,
  fast_breathing: /fast breathing|breathing fast|तेज़ सांस|तेज सांस|जलद श्वास/,
  not_feeding: /not (feeding|drinking milk|breastfeeding)|दूध नहीं पी|दूध पीत नाही|दूध पित नाही/,
  lethargy: /letharg\w*|unconscious|बेहोश|सुस्त|बेशुद्ध/,
};
const SEVERE = /severe|strong|very|bahut|tez|tej|तेज़|तेज|बहुत|तीव्र|खूप|ज़्यादा|जास्त|high/;
const NEG = /\b(no|not|without|nahi|nahin|nai|na|denies)\b|नहीं|नही|नाही|ना\b|नको|न है|मत/;
const PREGNANT = /pregnan\w*|garbh\w*|गर्भवती|गर्भ|गरोदर|pet se|पेट से|month pregnant|महीने की|महिन्यांची|महिन्याची/;
const CHILD = /\b(baby|child|infant|son|daughter|beta|beti|bachcha|bacha)\b|बच्चा|बच्ची|बच्चे|बेटा|बेटी|बाळ|मुलगा|मुलगी|शिशु/;
const STOP = new Set(['today', 'visited', 'visit', 'i', 'met', 'went', 'to', 'the', 'smt', 'mrs', 'ms', 'shrimati', 'patient', 'aaj', 'maine', 'home', 'house', 'आज', 'मैं', 'मैंने', 'श्रीमती', 'मी', 'आम्ही', 'घर', 'गई', 'गए', 'ok', 'okay', 'so', 'and', 'hello']);

const MEDS = [
  ['Iron (IFA) tablets', /\biron\b|\bifa\b|आयरन|आयर्न|लोह|आइरन|आयरन|folic|फोलिक/],
  ['Calcium tablets', /calcium|कैल्शियम|कॅल्शियम|कैल्सियम/],
  ['ORS', /\bors\b|ओआरएस|ओ आर एस|घोल/],
  ['Zinc tablets', /\bzinc\b|ज़िंक|जिंक|झिंक/],
  ['Albendazole', /albendazole|deworm\w*|कृमि|पेट के कीड़|जंत/],
  ['Paracetamol', /paracetamol|पैरासिटामोल|पॅरासिटामॉल/],
];

function clauses(text) {
  return text.split(/[,.;।!?]|\b(?:and|but|also)\b|\s(?:और|लेकिन|पर|आणि|पण|व)\s/).map((c) => c.trim()).filter(Boolean);
}

function num(m, i = 1) { return m ? Number(m[i]) : null; }

export function extractLocal(note) {
  const original = note.trim();
  const text = wordsToDigits(original.toLowerCase());
  const fields = {
    patient_name: null, patient_name_latin: null, beneficiary_type: null, pregnancy_months: null,
    systolic: null, diastolic: null, weight_kg: null, hemoglobin: null, muac_cm: null, child_age_months: null,
    symptoms: [], denied_symptoms: [], symptom_notes: [], medicines: [], services: [], notes: null, missing: [], clarifying_question: null,
  };

  const bp = text.match(/(?:\bbp\b|b\.p\.?|blood pressure|बीपी|बी पी|बी.पी.|ब्लड प्रेशर|रक्तदाब)\D{0,14}?(\d{2,3})\s*(?:\/|by|over|upon|on|बटा|बटे|बाय|बाई|पर|ऑन)\s*(\d{2,3})/)
    || text.match(/\b(\d{2,3})\s*(?:\/|by|over|बटा|बाय)\s*(\d{2,3})\b/);
  if (bp) { fields.systolic = num(bp, 1); fields.diastolic = num(bp, 2); }

  const months = text.match(/(\d{1,2})(?:st|nd|rd|th|वां|वें|वा|वे)?\s*(?:months?|mahine|mahina|maheene|महीने|महीना|महिने|महिना|महिन्यांची|महिन्याची|महिन्यांचा|माह)/);
  const isChild = CHILD.test(text) && !PREGNANT.test(text.replace(/महीने की|महिन्यांची|महिन्याची/g, ''));
  if (months) {
    if (isChild) fields.child_age_months = num(months);
    else if (Number(months[1]) <= 10) fields.pregnancy_months = num(months);
  }
  fields.beneficiary_type = isChild ? 'child' : (fields.pregnancy_months || PREGNANT.test(text)) ? 'pregnant' : null;

  const w = text.match(/(?:weight|wajan|वजन|वज़न)\D{0,10}(\d{1,3}(?:\.\d+)?)/) || text.match(/(\d{1,3}(?:\.\d+)?)\s*(?:kg|kilo|किलो)/);
  if (w) fields.weight_kg = Number(w[1]);
  const hb = text.match(/(?:\bhb\b|h\.b\.?|ha?emoglobin|हीमोग्लोबिन|हिमोग्लोबिन|एचबी)\D{0,10}(\d{1,2}(?:\.\d+)?)/);
  if (hb) fields.hemoglobin = Number(hb[1]);
  const muac = text.match(/(?:muac|मुआक|म्यूएक)\D{0,10}(\d{1,2}(?:\.\d+)?)/);
  if (muac) fields.muac_cm = Number(muac[1]);

  for (const clause of clauses(text)) {
    for (const [code, re] of Object.entries(SYMPTOMS)) {
      if (!re.test(clause)) continue;
      // test for "no" / "not" outside the matched words, so "baby is not moving" is a symptom, not a denial
      const negated = NEG.test(clause.replace(new RegExp(re.source, 'g'), ' '));
      if (code === 'swelling_feet' && SYMPTOMS.swelling_face_hands.test(clause)) continue;
      let c = code;
      if (code === 'headache' && SEVERE.test(clause)) c = 'severe_headache';
      if (code === 'fever' && SEVERE.test(clause)) c = 'high_fever';
      const list = negated ? fields.denied_symptoms : fields.symptoms;
      if (!list.includes(c)) list.push(c);
    }
  }
  fields.symptoms = fields.symptoms.filter((s) => !fields.denied_symptoms.includes(s));

  for (const [name, re] of MEDS) {
    if (!re.test(text)) continue;
    const q = text.match(new RegExp(`(\\d{1,3})\\s*(?:\\S+\\s){0,2}?(?:${re.source})`)) || text.match(new RegExp(`(?:${re.source})\\D{0,25}?(\\d{1,3})\\s*(?:tablets?|tabs?|goli|गोली|गोलियां|गोलियाँ|गोळ्या|sachets?|पैकेट)`));
    fields.medicines.push({ name, quantity: q ? Number(q[1]) : null });
  }

  const visited = original.match(/(?:visited|met|saw)\s+([A-Za-zऀ-ॿ]+)/i) || original.match(/([ऀ-ॿ]+|[A-Za-z]+)\s+(?:के घर|ke ghar|च्या घरी|यांच्या)/i);
  let name = visited ? visited[1] : null;
  if (!name) {
    const words = original.replace(/[,.।:;!?]/g, ' ').split(/\s+/).filter(Boolean);
    name = words.find((wd) => !STOP.has(wd.toLowerCase()) && !/\d/.test(wd) && !/^(baby|child|infant|बच्चा|बच्ची|बाळ|शिशु)$/i.test(wd)) || null;
    if (name && (EN_UNITS[name.toLowerCase()] !== undefined || HI[name] !== undefined || /^(bp|बीपी|baby|child|बच्चा|बाळ)$/i.test(name))) name = null;
  }
  if (name) {
    fields.patient_name = /^[a-z]/i.test(name) ? name[0].toUpperCase() + name.slice(1).toLowerCase() : name;
    fields.patient_name_latin = /^[a-z]/i.test(name) ? fields.patient_name : null;
  }

  if (!fields.patient_name) fields.missing.push('name');
  if (fields.beneficiary_type === 'pregnant') {
    if (!fields.systolic) fields.missing.push('bp');
    if (!fields.pregnancy_months) fields.missing.push('pregnancy_months');
  }
  if (fields.beneficiary_type === 'child' && !fields.weight_kg && !fields.muac_cm) fields.missing.push('weight');
  return fields;
}
