// Screens added in v2: vaccination card, delivery form, privacy tools, PIN change, photo import of paper registers,
// and the supervisor overview (villages, weekly digest, audit log). app.js passes its helpers in through init().
import { ApiError, api, saveVisit, state } from './api.js';
import { getLang } from './i18n.js';
import { loadRules, symptomLabel } from './rules.js';

let C = null;
export const init = (ctx) => { C = ctx; };

// Text for these screens. English is the fallback for any language or key that is missing.
const X = {
  en: {
    vac_title: 'Vaccination card', vac_summary: '{given} of {total} doses given', vac_overdue: 'Overdue', vac_due: 'Due now', vac_upcoming: 'Coming up', vac_given: 'Given',
    vac_give: 'Mark given', vac_undo: 'Undo', vac_on: 'on {date}', vac_due_on: 'due {date}', vac_none_dob: 'Add the child\'s age at the next visit to see due dates.',
    vac_more: 'Show all doses', vac_check: 'Check against the child\'s own card before marking.',
    delivery_btn: 'Record delivery', delivery_title: 'Record delivery', outcome: 'Outcome', out_live_birth: 'Live birth', out_stillbirth: 'Stillbirth', out_miscarriage: 'Miscarriage',
    del_date: 'Date', place: 'Place', place_institution: 'Hospital / health centre', place_home: 'Home', baby_name: 'Baby\'s name (optional)', baby_sex: 'Baby\'s sex',
    sex_f: 'Girl', sex_m: 'Boy', birth_weight: 'Birth weight (kg)', mother_signs: 'Any danger signs in the mother now?', baby_signs: 'Any danger signs in the baby?',
    birth_doses: 'BCG, OPV-0 and Hep B birth dose given', save: 'Save', cancel: 'Cancel', delivery_saved: 'Delivery recorded', needs_network: 'This needs a network connection. Try again when online.',
    postnatal_title: 'After delivery', delivered_on: 'Delivered on {date}', postnatal_hint: 'Home visits at days 3, 7, 14, 21, 28 and 42.',
    privacy_title: 'Privacy', consent_yes: 'Family has agreed to be contacted', consent_no: 'No family consent recorded', consent_give: 'Family agrees', consent_withdraw: 'Withdraw consent',
    consent_hint: 'Without consent, Bolti sends no messages to the family.', export_btn: 'Download her records', erase_btn: 'Erase all her records',
    erase_title: 'Erase {name}?', erase_body: 'This permanently deletes {name} and every visit, alert and register entry for her. It cannot be undone. Her name is not kept in the audit log.',
    erase_confirm: 'Type ERASE to confirm', erase_word: 'ERASE', erased: 'Records erased', consent_saved: 'Saved',
    pin_title: 'Change PIN', pin_old: 'Current PIN', pin_new: 'New 4-digit PIN', pin_again: 'New PIN again', pin_saved: 'PIN changed', pin_mismatch: 'The two new PINs do not match.',
    pin_bad: 'Choose 4 digits that are not all the same or in a row like 1234.', pin_wrong: 'The current PIN is wrong.', pin_locked: 'Too many wrong tries. Wait a few minutes.',
    pin_must: 'Please set your own PIN before you continue.', change_pin: 'Change PIN', import_btn: 'Import a paper register page',
    imp_title: 'Import from paper register', imp_sub: 'Take a clear photo of one page. Bolti reads the rows. Nothing is saved until you check each row and tap Save. The photo is not stored.',
    imp_pick: 'Take or choose a photo', imp_reading: 'Reading the page…', imp_rows: '{n} rows found', imp_none: 'No rows could be read. Try a clearer photo of one page.',
    imp_save: 'Save', imp_skip: 'Skip', imp_saved: 'Saved', imp_skipped: 'Skipped', imp_new: 'New person', imp_match: 'Matches {name}', imp_low: 'Low confidence. Check carefully.',
    imp_save_all: 'Save all remaining', imp_off: 'Photo reading needs Gemini, which is not switched on for this server.', imp_failed: 'Could not read the photo. Try a clearer, well-lit photo of one page.',
    imp_big: 'The photo is too large.', imp_queued: 'Saved on this phone. It will send when online.', imp_noname: 'No name', imp_title_note: 'Check each row against the paper before saving.',
    vil_title: 'Villages', vil_workers: 'workers', vil_referrals: 'open referrals', vil_stale: 'stuck over 48 h', vil_overdue: 'overdue visits', vil_vaccines: 'vaccines overdue',
    vil_gaps: 'care gaps', vil_visits: 'visits, 7 days', vil_none: 'No villages yet.',
    dig_title: 'Weekly digest', dig_copy: 'Copy', dig_copied: 'Copied', dig_wa: 'WhatsApp', dig_days: 'Last {n} days', dig_note: 'Written from the records. No AI.',
    aud_title: 'Audit log', aud_sub: 'Who did what, and when. Names of erased people are never kept.', aud_none: 'Nothing recorded yet.', aud_more: 'Latest {n} entries',
    kind_postnatal: 'Mother after delivery', kind_newborn: 'Newborn',
  },
  hi: {
    vac_title: 'टीकाकरण कार्ड', vac_summary: '{total} में से {given} टीके लगे', vac_overdue: 'देर हो चुकी', vac_due: 'अभी लगना है', vac_upcoming: 'आगे', vac_given: 'लग चुके',
    vac_give: 'लगा दिया', vac_undo: 'वापस करें', vac_on: '{date} को', vac_due_on: 'देय {date}', vac_none_dob: 'तारीख़ें देखने के लिए अगली भेंट में बच्चे की उम्र जोड़ें।',
    vac_more: 'सभी टीके दिखाएँ', vac_check: 'निशान लगाने से पहले बच्चे का अपना कार्ड देख लें।',
    delivery_btn: 'प्रसव दर्ज करें', delivery_title: 'प्रसव दर्ज करें', outcome: 'परिणाम', out_live_birth: 'जीवित जन्म', out_stillbirth: 'मृत जन्म', out_miscarriage: 'गर्भपात',
    del_date: 'तारीख़', place: 'स्थान', place_institution: 'अस्पताल / स्वास्थ्य केंद्र', place_home: 'घर', baby_name: 'बच्चे का नाम (वैकल्पिक)', baby_sex: 'बच्चे का लिंग',
    sex_f: 'बेटी', sex_m: 'बेटा', birth_weight: 'जन्म के समय वज़न (किलो)', mother_signs: 'क्या माँ में अभी कोई खतरे के लक्षण हैं?', baby_signs: 'क्या बच्चे में कोई खतरे के लक्षण हैं?',
    birth_doses: 'बीसीजी, ओपीवी-0 और हेप बी जन्म की खुराक लगी', save: 'सहेजें', cancel: 'रद्द करें', delivery_saved: 'प्रसव दर्ज हो गया', needs_network: 'इसके लिए नेटवर्क चाहिए। नेटवर्क आने पर फिर कोशिश करें।',
    postnatal_title: 'प्रसव के बाद', delivered_on: 'प्रसव {date} को', postnatal_hint: 'घर-भेंट दिन 3, 7, 14, 21, 28 और 42 पर।',
    privacy_title: 'गोपनीयता', consent_yes: 'परिवार संपर्क के लिए सहमत है', consent_no: 'परिवार की सहमति दर्ज नहीं', consent_give: 'परिवार सहमत है', consent_withdraw: 'सहमति वापस लें',
    consent_hint: 'सहमति के बिना बोलती डायरी परिवार को कोई संदेश नहीं भेजती।', export_btn: 'उनके रिकॉर्ड डाउनलोड करें', erase_btn: 'उनके सभी रिकॉर्ड मिटाएँ',
    erase_title: '{name} को मिटाएँ?', erase_body: 'इससे {name} और उनकी हर भेंट, अलर्ट और रजिस्टर प्रविष्टि हमेशा के लिए हट जाएगी। यह वापस नहीं होगा। ऑडिट लॉग में नाम नहीं रखा जाता।',
    erase_confirm: 'पुष्टि के लिए ERASE लिखें', erase_word: 'ERASE', erased: 'रिकॉर्ड मिटा दिए गए', consent_saved: 'सहेजा गया',
    pin_title: 'पिन बदलें', pin_old: 'अभी का पिन', pin_new: 'नया 4-अंकों का पिन', pin_again: 'नया पिन दोबारा', pin_saved: 'पिन बदल गया', pin_mismatch: 'दोनों नए पिन एक जैसे नहीं हैं।',
    pin_bad: '4 अंक चुनें जो सब एक जैसे या 1234 जैसे क्रम में न हों।', pin_wrong: 'अभी का पिन गलत है।', pin_locked: 'बहुत गलत कोशिशें। कुछ मिनट रुकें।',
    pin_must: 'आगे बढ़ने से पहले अपना पिन बनाएँ।', change_pin: 'पिन बदलें', import_btn: 'कागज़ी रजिस्टर का पन्ना लाएँ',
    imp_title: 'कागज़ी रजिस्टर से लाएँ', imp_sub: 'एक पन्ने की साफ़ फोटो लें। बोलती डायरी पंक्तियाँ पढ़ेगी। हर पंक्ति जाँचकर सहेजें दबाने तक कुछ सहेजा नहीं जाता। फोटो रखी नहीं जाती।',
    imp_pick: 'फोटो लें या चुनें', imp_reading: 'पन्ना पढ़ रहे हैं…', imp_rows: '{n} पंक्तियाँ मिलीं', imp_none: 'कोई पंक्ति नहीं पढ़ी जा सकी। एक पन्ने की साफ़ फोटो लें।',
    imp_save: 'सहेजें', imp_skip: 'छोड़ें', imp_saved: 'सहेजा', imp_skipped: 'छोड़ा', imp_new: 'नई महिला/बच्चा', imp_match: '{name} से मेल', imp_low: 'भरोसा कम है। ध्यान से जाँचें।',
    imp_save_all: 'बाकी सब सहेजें', imp_off: 'फोटो पढ़ने के लिए Gemini चाहिए, जो इस सर्वर पर चालू नहीं है।', imp_failed: 'फोटो नहीं पढ़ी जा सकी। रोशनी में एक पन्ने की साफ़ फोटो लें।',
    imp_big: 'फोटो बहुत बड़ी है।', imp_queued: 'इस फोन में सहेजा। नेटवर्क आने पर भेजा जाएगा।', imp_noname: 'नाम नहीं', imp_title_note: 'सहेजने से पहले हर पंक्ति कागज़ से मिलाएँ।',
    vil_title: 'गाँव', vil_workers: 'कार्यकर्ता', vil_referrals: 'खुले रेफरल', vil_stale: '48 घंटे से अटके', vil_overdue: 'छूटी भेंटें', vil_vaccines: 'छूटे टीके',
    vil_gaps: 'देखभाल की कमियाँ', vil_visits: 'भेंट, 7 दिन', vil_none: 'अभी कोई गाँव नहीं।',
    dig_title: 'साप्ताहिक सार', dig_copy: 'कॉपी', dig_copied: 'कॉपी हुआ', dig_wa: 'व्हाट्सऐप', dig_days: 'पिछले {n} दिन', dig_note: 'रिकॉर्ड से लिखा गया। AI नहीं।',
    aud_title: 'ऑडिट लॉग', aud_sub: 'किसने क्या किया और कब। मिटाए गए लोगों के नाम नहीं रखे जाते।', aud_none: 'अभी कुछ दर्ज नहीं।', aud_more: 'ताज़ा {n} प्रविष्टियाँ',
    kind_postnatal: 'प्रसव के बाद माँ', kind_newborn: 'नवजात',
  },
  mr: {
    vac_title: 'लसीकरण कार्ड', vac_summary: '{total} पैकी {given} डोस दिले', vac_overdue: 'उशीर झाला', vac_due: 'आता द्यायचे', vac_upcoming: 'पुढे', vac_given: 'दिले',
    vac_give: 'दिले', vac_undo: 'मागे घ्या', vac_on: '{date} रोजी', vac_due_on: 'देय {date}', vac_none_dob: 'तारखा पाहण्यासाठी पुढच्या भेटीत बाळाचे वय जोडा.',
    vac_more: 'सर्व डोस दाखवा', vac_check: 'खूण करण्यापूर्वी बाळाचे स्वतःचे कार्ड तपासा.',
    delivery_btn: 'प्रसूती नोंदवा', delivery_title: 'प्रसूती नोंदवा', outcome: 'निकाल', out_live_birth: 'जिवंत जन्म', out_stillbirth: 'मृत जन्म', out_miscarriage: 'गर्भपात',
    del_date: 'तारीख', place: 'ठिकाण', place_institution: 'रुग्णालय / आरोग्य केंद्र', place_home: 'घर', baby_name: 'बाळाचे नाव (ऐच्छिक)', baby_sex: 'बाळाचे लिंग',
    sex_f: 'मुलगी', sex_m: 'मुलगा', birth_weight: 'जन्मावेळी वजन (किलो)', mother_signs: 'आईमध्ये आता काही धोक्याची लक्षणे आहेत का?', baby_signs: 'बाळामध्ये काही धोक्याची लक्षणे आहेत का?',
    birth_doses: 'बीसीजी, ओपीव्ही-0 आणि हेप बी जन्मावेळचा डोस दिला', save: 'जतन करा', cancel: 'रद्द करा', delivery_saved: 'प्रसूती नोंदवली', needs_network: 'यासाठी नेटवर्क हवे. नेटवर्क आल्यावर पुन्हा प्रयत्न करा.',
    postnatal_title: 'प्रसूतीनंतर', delivered_on: 'प्रसूती {date} रोजी', postnatal_hint: 'गृहभेटी दिवस 3, 7, 14, 21, 28 आणि 42 ला.',
    privacy_title: 'गोपनीयता', consent_yes: 'कुटुंबाने संपर्काला संमती दिली आहे', consent_no: 'कुटुंबाची संमती नोंदलेली नाही', consent_give: 'कुटुंब संमत आहे', consent_withdraw: 'संमती मागे घ्या',
    consent_hint: 'संमतीशिवाय बोलती डायरी कुटुंबाला कोणताही संदेश पाठवत नाही.', export_btn: 'तिच्या नोंदी डाउनलोड करा', erase_btn: 'तिच्या सर्व नोंदी पुसा',
    erase_title: '{name} यांना पुसायचे?', erase_body: 'यामुळे {name} आणि त्यांच्या प्रत्येक भेटी, सूचना व रजिस्टर नोंदी कायमच्या जातील. हे परत होणार नाही. ऑडिट लॉगमध्ये नाव ठेवले जात नाही.',
    erase_confirm: 'खात्रीसाठी ERASE लिहा', erase_word: 'ERASE', erased: 'नोंदी पुसल्या', consent_saved: 'जतन केले',
    pin_title: 'पिन बदला', pin_old: 'सध्याचा पिन', pin_new: 'नवा 4 अंकी पिन', pin_again: 'नवा पिन पुन्हा', pin_saved: 'पिन बदलला', pin_mismatch: 'दोन्ही नवे पिन सारखे नाहीत.',
    pin_bad: '4 अंक निवडा जे सर्व सारखे किंवा 1234 सारख्या क्रमात नसतील.', pin_wrong: 'सध्याचा पिन चुकीचा आहे.', pin_locked: 'खूप चुकीचे प्रयत्न. काही मिनिटे थांबा.',
    pin_must: 'पुढे जाण्यापूर्वी तुमचा स्वतःचा पिन ठेवा.', change_pin: 'पिन बदला', import_btn: 'कागदी रजिस्टरचे पान आणा',
    imp_title: 'कागदी रजिस्टरमधून आणा', imp_sub: 'एका पानाचा स्पष्ट फोटो घ्या. बोलती डायरी ओळी वाचेल. प्रत्येक ओळ तपासून जतन करा दाबेपर्यंत काही जतन होत नाही. फोटो ठेवला जात नाही.',
    imp_pick: 'फोटो घ्या किंवा निवडा', imp_reading: 'पान वाचत आहे…', imp_rows: '{n} ओळी सापडल्या', imp_none: 'एकही ओळ वाचता आली नाही. एका पानाचा स्पष्ट फोटो घ्या.',
    imp_save: 'जतन करा', imp_skip: 'सोडा', imp_saved: 'जतन केले', imp_skipped: 'सोडले', imp_new: 'नवीन व्यक्ती', imp_match: '{name} शी जुळते', imp_low: 'खात्री कमी आहे. काळजीपूर्वक तपासा.',
    imp_save_all: 'उरलेले सर्व जतन करा', imp_off: 'फोटो वाचण्यासाठी Gemini हवे, ते या सर्व्हरवर सुरू नाही.', imp_failed: 'फोटो वाचता आला नाही. उजेडात एका पानाचा स्पष्ट फोटो घ्या.',
    imp_big: 'फोटो खूप मोठा आहे.', imp_queued: 'या फोनवर जतन केले. नेटवर्क आल्यावर पाठवले जाईल.', imp_noname: 'नाव नाही', imp_title_note: 'जतन करण्यापूर्वी प्रत्येक ओळ कागदाशी जुळवा.',
    vil_title: 'गावे', vil_workers: 'कार्यकर्त्या', vil_referrals: 'खुले रेफरल', vil_stale: '48 तासांपासून अडकलेले', vil_overdue: 'चुकलेल्या भेटी', vil_vaccines: 'चुकलेली लसीकरणे',
    vil_gaps: 'काळजीतील कमतरता', vil_visits: 'भेटी, 7 दिवस', vil_none: 'अजून गावे नाहीत.',
    dig_title: 'साप्ताहिक सारांश', dig_copy: 'कॉपी', dig_copied: 'कॉपी झाले', dig_wa: 'व्हॉट्सअॅप', dig_days: 'गेले {n} दिवस', dig_note: 'नोंदींवरून लिहिले. AI नाही.',
    aud_title: 'ऑडिट लॉग', aud_sub: 'कोणी काय केले आणि कधी. पुसलेल्या व्यक्तींची नावे ठेवली जात नाहीत.', aud_none: 'अजून काही नोंद नाही.', aud_more: 'ताज्या {n} नोंदी',
    kind_postnatal: 'प्रसूतीनंतरची आई', kind_newborn: 'नवजात बाळ',
  },
  // Bengali and Telugu are beta: the main screens are translated, the rest shows English until a native speaker reviews them.
  bn: {
    vac_title: 'টিকার কার্ড', vac_summary: '{total}টির মধ্যে {given}টি ডোজ দেওয়া হয়েছে', vac_overdue: 'দেরি হয়েছে', vac_due: 'এখন দিতে হবে', vac_upcoming: 'সামনে', vac_given: 'দেওয়া হয়েছে',
    vac_give: 'দেওয়া হয়েছে', vac_undo: 'ফিরিয়ে নিন', delivery_btn: 'প্রসব নথিভুক্ত করুন', save: 'সংরক্ষণ', cancel: 'বাতিল',
    privacy_title: 'গোপনীয়তা', change_pin: 'পিন বদলান', pin_title: 'পিন বদলান', imp_title: 'কাগজের রেজিস্টার থেকে আনুন', imp_save: 'সংরক্ষণ', imp_skip: 'বাদ দিন',
    vil_title: 'গ্রাম', dig_title: 'সাপ্তাহিক সারাংশ', dig_copy: 'কপি', aud_title: 'অডিট লগ', kind_postnatal: 'প্রসবের পরের মা', kind_newborn: 'নবজাতক',
  },
  te: {
    vac_title: 'టీకా కార్డు', vac_summary: '{total}లో {given} డోసులు ఇచ్చారు', vac_overdue: 'ఆలస్యమైంది', vac_due: 'ఇప్పుడు ఇవ్వాలి', vac_upcoming: 'రాబోయేవి', vac_given: 'ఇచ్చారు',
    vac_give: 'ఇచ్చాను', vac_undo: 'వెనక్కి', delivery_btn: 'ప్రసవం నమోదు చేయండి', save: 'సేవ్', cancel: 'రద్దు',
    privacy_title: 'గోప్యత', change_pin: 'పిన్ మార్చండి', pin_title: 'పిన్ మార్చండి', imp_title: 'కాగితపు రిజిస్టర్ నుండి తీసుకోండి', imp_save: 'సేవ్', imp_skip: 'వదిలేయండి',
    vil_title: 'గ్రామాలు', dig_title: 'వారపు సారాంశం', dig_copy: 'కాపీ', aud_title: 'ఆడిట్ లాగ్', kind_postnatal: 'ప్రసవం తర్వాత తల్లి', kind_newborn: 'నవజాత శిశువు',
  },
};
const tx = (k, v = {}) => (X[getLang()]?.[k] ?? X.en[k] ?? k).replace(/\{(\w+)\}/g, (_, n) => v[n] ?? '');
export const extraText = tx;
const doseName = (n) => (typeof n === 'object' ? (n[getLang()] || n.en) : n);
const day = (iso) => C.fmtDate(iso, { day: 'numeric', month: 'short', year: 'numeric' });
const today = () => new Date().toISOString().slice(0, 10);
const offline = (e) => e instanceof ApiError && e.status === 0;
const fail = (e, fallback) => C.toast(offline(e) ? tx('needs_network') : (e?.message || fallback || tx('needs_network')), 'err');

// ------------------------------------------------------------------ profile sections
export function profileExtras(b, worker) {
  const { esc, icon } = C;
  const parts = [];
  if (b.kind === 'postnatal') {
    parts.push(`<div class="gap-card calm"><strong>${icon('heart-pulse', 'tiny')} ${tx('postnatal_title')}</strong>
      ${b.delivered_on ? `<span class="gap">${esc(tx('delivered_on', { date: day(b.delivered_on) }))}</span>` : ''}
      <span class="gap">${esc(tx('postnatal_hint'))}</span></div>`);
  }
  if (worker && b.kind === 'pregnant') {
    parts.push(`<button class="btn ghost" data-x="delivery">${icon('baby')} ${tx('delivery_btn')}</button>`);
  }
  if ((b.kind === 'child' || b.kind === 'newborn') && b.vaccines) {
    const card = b.vaccines.card || [], sum = b.vaccines.summary || {};
    const row = (r) => `<li class="vac ${r.status}">
      <span class="vac-name">${esc(doseName(r.name))}</span>
      <span class="vac-when">${r.status === 'given' ? esc(tx('vac_on', { date: day(r.given_on) })) : r.due_on ? esc(tx('vac_due_on', { date: day(r.due_on) })) : ''}</span>
      ${worker && r.status === 'given' ? `<button class="link-btn" data-x="vac-undo" data-code="${esc(r.code)}">${tx('vac_undo')}</button>` : ''}
      ${worker && r.status !== 'given' && (r.status === 'due' || r.status === 'overdue') ? `<button class="btn small" data-x="vac-give" data-code="${esc(r.code)}">${icon('check', 'tiny')} ${tx('vac_give')}</button>` : ''}
    </li>`;
    const group = (status, title) => {
      const rows = card.filter((r) => r.status === status);
      return rows.length ? `<h4 class="vac-h ${status}">${title} · ${rows.length}</h4><ul class="vac-list">${rows.map(row).join('')}</ul>` : '';
    };
    const upcoming = card.filter((r) => r.status === 'upcoming');
    parts.push(`<section class="vac-card">
      <h3 class="block-title">${icon('shield-check')} ${tx('vac_title')} <small>${esc(tx('vac_summary', { given: sum.given ?? 0, total: sum.total ?? card.length }))}</small></h3>
      ${card.every((r) => !r.due_on) ? `<p class="note">${tx('vac_none_dob')}</p>` : ''}
      ${group('overdue', tx('vac_overdue'))}${group('due', tx('vac_due'))}
      ${upcoming.length ? `<details><summary>${tx('vac_upcoming')} · ${upcoming.length}</summary><ul class="vac-list">${upcoming.map(row).join('')}</ul></details>` : ''}
      <details><summary>${tx('vac_given')} · ${sum.given ?? 0}</summary><ul class="vac-list">${card.filter((r) => r.status === 'given').map(row).join('') || ''}</ul></details>
      ${worker ? `<p class="fine">${tx('vac_check')}</p>` : ''}
    </section>`);
  }
  if (worker) {
    parts.push(`<section class="privacy-card">
      <h3 class="block-title">${icon('shield-check')} ${tx('privacy_title')}</h3>
      <p>${b.consent_at ? icon('circle-check', 'tiny') + ' ' + esc(tx('consent_yes')) : esc(tx('consent_no'))}</p>
      <p class="fine">${tx('consent_hint')}</p>
      <div class="profile-actions">
        <button class="btn ghost" data-x="consent" data-given="${b.consent_at ? '0' : '1'}">${b.consent_at ? tx('consent_withdraw') : tx('consent_give')}</button>
        <button class="btn ghost" data-x="export">${icon('download')} ${tx('export_btn')}</button>
        <button class="btn ghost danger-text" data-x="erase">${tx('erase_btn')}</button>
      </div></section>`);
  }
  return parts.join('');
}

export function bindProfileExtras(root, b) {
  root.addEventListener('click', async (e) => {
    const el = e.target.closest('[data-x]');
    if (!el) return;
    const x = el.dataset.x;
    try {
      if (x === 'vac-give') { await api(`/api/beneficiaries/${b.id}/vaccinations`, { method: 'POST', json: { code: el.dataset.code } }); C.toast(tx('consent_saved'), 'ok'); C.render(); }
      if (x === 'vac-undo') { await api(`/api/beneficiaries/${b.id}/vaccinations/${encodeURIComponent(el.dataset.code)}`, { method: 'DELETE' }); C.render(); }
      if (x === 'consent') { await api(`/api/beneficiaries/${b.id}/consent`, { method: 'POST', json: { given: el.dataset.given === '1' } }); C.toast(tx('consent_saved'), 'ok'); C.render(); }
      if (x === 'export') {
        const res = await api(`/api/beneficiaries/${b.id}/export`, { raw: true });
        const url = URL.createObjectURL(await res.blob());
        const a = Object.assign(document.createElement('a'), { href: url, download: `bolti-${b.id}-records.json` });
        document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
      }
      if (x === 'erase') eraseSheet(b);
      if (x === 'delivery') await deliverySheet(b);
    } catch (err) { fail(err); }
  });
}

function eraseSheet(b) {
  const { esc, openSheet, closeSheet } = C;
  openSheet(`<h2 class="sheet-title">${esc(tx('erase_title', { name: b.name }))}</h2>
    <p>${esc(tx('erase_body', { name: b.name }))}</p>
    <label class="field"><span>${tx('erase_confirm')}</span><input class="input" id="eraseWord" autocomplete="off" autocapitalize="characters"></label>
    <div class="sheet-actions"><button class="btn ghost" data-close>${tx('cancel')}</button><button class="btn danger" id="eraseGo" disabled>${tx('erase_btn')}</button></div>`, (p) => {
    const go = C.$('#eraseGo', p), inp = C.$('#eraseWord', p);
    inp.addEventListener('input', () => { go.disabled = inp.value.trim().toUpperCase() !== tx('erase_word'); });
    go.addEventListener('click', async () => {
      go.disabled = true;
      try { await api(`/api/beneficiaries/${b.id}?confirm=erase`, { method: 'DELETE' }); closeSheet(); C.toast(tx('erased'), 'ok'); C.go('home'); }
      catch (err) { go.disabled = false; fail(err); }
    });
  });
}

async function deliverySheet(b) {
  await loadRules();
  const { esc, openSheet, closeSheet } = C;
  const seg = (name, opts, on) => `<div class="seg wrap">${opts.map(([v, l]) => `<label class="seg-opt"><input type="radio" name="${name}" value="${v}" ${v === on ? 'checked' : ''}><span>${esc(l)}</span></label>`).join('')}</div>`;
  const chips = (name, codes) => `<div class="chips">${codes.map((c) => `<label class="chip-opt"><input type="checkbox" name="${name}" value="${c}"><span>${esc(symptomLabel(c, getLang()))}</span></label>`).join('')}</div>`;
  openSheet(`<h2 class="sheet-title">${tx('delivery_title')}</h2>
    <form id="delForm" class="form-grid">
      <fieldset><legend>${tx('outcome')}</legend>${seg('outcome', [['live_birth', tx('out_live_birth')], ['stillbirth', tx('out_stillbirth')], ['miscarriage', tx('out_miscarriage')]], 'live_birth')}</fieldset>
      <label class="field"><span>${tx('del_date')}</span><input class="input" type="date" name="delivered_on" value="${today()}" max="${today()}"></label>
      <fieldset><legend>${tx('place')}</legend>${seg('place', [['institution', tx('place_institution')], ['home', tx('place_home')]], 'institution')}</fieldset>
      <div id="babyBits">
        <label class="field"><span>${tx('baby_name')}</span><input class="input" name="baby_name" autocomplete="off"></label>
        <fieldset><legend>${tx('baby_sex')}</legend>${seg('baby_sex', [['f', tx('sex_f')], ['m', tx('sex_m')]], '')}</fieldset>
        <label class="field"><span>${tx('birth_weight')}</span><input class="input" type="number" step="0.1" min="0.4" max="6" name="birth_weight_kg" inputmode="decimal"></label>
        <fieldset><legend>${tx('baby_signs')}</legend>${chips('baby_symptoms', ['jaundice', 'hypothermia', 'umbilical_infection', 'not_feeding', 'fast_breathing', 'chest_indrawing', 'lethargy'])}</fieldset>
        <label class="toggle"><input type="checkbox" name="birth_doses_given"><span>${tx('birth_doses')}</span></label>
      </div>
      <fieldset><legend>${tx('mother_signs')}</legend>${chips('mother_symptoms', ['bleeding', 'high_fever', 'foul_discharge', 'severe_headache', 'convulsions', 'breathlessness'])}</fieldset>
    </form>
    <div class="sheet-actions"><button class="btn ghost" data-close>${tx('cancel')}</button><button class="btn primary" id="delGo">${tx('save')}</button></div>`, (p) => {
    const form = C.$('#delForm', p);
    const sync = () => { C.$('#babyBits', p).hidden = form.outcome.value !== 'live_birth'; };
    form.addEventListener('change', sync); sync();
    C.$('#delGo', p).addEventListener('click', async (ev) => {
      const fd = new FormData(form), live = fd.get('outcome') === 'live_birth';
      const w = parseFloat(fd.get('birth_weight_kg'));
      const body = { outcome: fd.get('outcome'), delivered_on: fd.get('delivered_on') || today(), place: fd.get('place'),
        mother_symptoms: fd.getAll('mother_symptoms'),
        ...(live ? { baby_name: (fd.get('baby_name') || '').trim() || null, baby_sex: fd.get('baby_sex') || null, birth_weight_kg: Number.isFinite(w) ? w : null,
          baby_symptoms: fd.getAll('baby_symptoms'), birth_doses_given: fd.get('birth_doses_given') === 'on' } : {}) };
      ev.target.disabled = true;
      try {
        const out = await api(`/api/beneficiaries/${b.id}/delivery`, { method: 'POST', json: body });
        closeSheet(); C.toast(tx('delivery_saved'), 'ok');
        if (out?.baby?.id) C.go(`b/${out.baby.id}`); else C.render();
      } catch (err) { ev.target.disabled = false; fail(err); }
    });
  });
}

// ------------------------------------------------------------------ PIN change
export function openChangePin(forced = false) {
  const { openSheet, closeSheet, $ } = C;
  openSheet(`<h2 class="sheet-title">${tx('pin_title')}</h2>
    ${forced ? `<p class="note">${tx('pin_must')}</p>` : ''}
    <form id="pinForm" class="form-grid">
      ${[['old_pin', 'pin_old'], ['new_pin', 'pin_new'], ['again', 'pin_again']].map(([n, k]) => `<label class="field"><span>${tx(k)}</span><input class="input" type="password" name="${n}" inputmode="numeric" pattern="[0-9]*" maxlength="4" autocomplete="off"></label>`).join('')}
      <p class="pin-err" role="alert"></p>
    </form>
    <div class="sheet-actions">${forced ? '' : `<button class="btn ghost" data-close>${tx('cancel')}</button>`}<button class="btn primary" id="pinGo">${tx('save')}</button></div>`, (p) => {
    const err = $('.pin-err', p);
    $('#pinGo', p).addEventListener('click', async (ev) => {
      const f = new FormData($('#pinForm', p)), old = f.get('old_pin').trim(), nw = f.get('new_pin').trim();
      if (!/^\d{4}$/.test(nw) || /^(\d)\1{3}$/.test(nw) || '0123456789'.includes(nw) || '9876543210'.includes(nw)) { err.textContent = tx('pin_bad'); return; }
      if (nw !== f.get('again').trim()) { err.textContent = tx('pin_mismatch'); return; }
      ev.target.disabled = true; err.textContent = '';
      try { await api('/api/me/pin', { method: 'POST', json: { old_pin: old, new_pin: nw } }); closeSheet(); C.toast(tx('pin_saved'), 'ok'); }
      catch (e) { ev.target.disabled = false; err.textContent = e.status === 429 ? tx('pin_locked') : e.status === 401 ? tx('pin_wrong') : e.status === 400 ? tx('pin_bad') : tx('needs_network'); }
    });
  });
}

// ------------------------------------------------------------------ photo import
async function shrink(file) {
  try {
    const bmp = await createImageBitmap(file);
    const scale = Math.min(1, 2000 / Math.max(bmp.width, bmp.height));
    const c = Object.assign(document.createElement('canvas'), { width: Math.round(bmp.width * scale), height: Math.round(bmp.height * scale) });
    c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
    const blob = await new Promise((r) => c.toBlob(r, 'image/jpeg', 0.85));
    return blob || file;
  } catch { return file; }
}

function rowSummary(f) {
  const bits = [];
  if (f.pregnancy_months) bits.push(`${f.pregnancy_months} m`);
  if (f.systolic) bits.push(`BP ${f.systolic}/${f.diastolic ?? '?'}`);
  if (f.weight_kg) bits.push(`${f.weight_kg} kg`);
  if (f.hemoglobin) bits.push(`Hb ${f.hemoglobin}`);
  if (f.muac_cm) bits.push(`MUAC ${f.muac_cm}`);
  if (f.child_age_months) bits.push(`${f.child_age_months} m`);
  for (const s of f.symptoms || []) bits.push(symptomLabel(s, getLang()));
  for (const m of f.medicines || []) bits.push(`${m.name}${m.quantity ? ' ×' + m.quantity : ''}`);
  return bits.join(' · ');
}

function recordedAt(date) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date || '')) return new Date().toISOString();
  const d = new Date(date + 'T09:00:00Z'), age = (Date.now() - d.getTime()) / 864e5;
  return age < 0 || age > 390 ? new Date().toISOString() : d.toISOString();
}

export async function viewImport(query, alive) {
  const { esc, icon, view, $, $$ } = C;
  await loadRules();
  view().innerHTML = `<section class="import">
    <header class="sub-head"><a class="icon-btn" href="javascript:history.back()" aria-label="Back">${icon('arrow-left')}</a><h1>${tx('imp_title')}</h1></header>
    <p class="note">${tx('imp_sub')}</p>
    <label class="btn primary file-btn">${icon('plus')} ${tx('imp_pick')}<input type="file" id="impFile" accept="image/*" capture="environment" hidden></label>
    <div id="impOut" aria-live="polite"></div></section>`;
  const out = $('#impOut');
  $('#impFile').addEventListener('change', async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    out.innerHTML = `<p class="note"><span class="spinner"></span> ${tx('imp_reading')}</p>`;
    try {
      const body = new FormData();
      const img = await shrink(file);
      body.append('image', img, 'page.jpg'); body.append('lang', getLang());
      const res = await api('/api/import/photo', { method: 'POST', body });
      if (!alive()) return;
      showRows(out, res);
    } catch (err) {
      out.innerHTML = `<p class="risk refer compact">${esc(err.status === 503 ? tx('imp_off') : err.status === 413 ? tx('imp_big') : err.status === 0 ? tx('needs_network') : tx('imp_failed'))}</p>`;
    }
  });
  function showRows(host, res) {
    const rows = res.rows || [];
    if (!rows.length) { host.innerHTML = `<p class="note">${tx('imp_none')}</p>`; return; }
    host.innerHTML = `<p class="block-title">${esc(tx('imp_rows', { n: rows.length }))}</p><p class="fine">${tx('imp_title_note')}</p>
      ${res.note ? `<p class="fine">${esc(res.note)}</p>` : ''}
      ${rows.map((r, i) => `<article class="imp-row ${r.risk.level}" data-i="${i}">
        <header><strong>${esc(r.fields.patient_name || tx('imp_noname'))}</strong>
          <span class="pill ${r.match ? 'ok' : ''}">${esc(r.match ? tx('imp_match', { name: r.match.name }) : tx('imp_new'))}</span></header>
        <p>${esc(rowSummary(r.fields)) || '—'}</p>
        ${r.row_text ? `<p class="tl-said">“${esc(r.row_text)}”</p>` : ''}
        ${r.risk.reasons.length ? `<p class="risk-line ${r.risk.level}">${esc(r.risk.reasons.map((x) => x.text?.[getLang()] || x.text?.en).join(', '))}</p>` : ''}
        ${r.confidence === 'low' ? `<p class="fine hot">${tx('imp_low')}</p>` : ''}
        <div class="imp-actions"><button class="btn primary small" data-save="${i}">${tx('imp_save')}</button><button class="btn ghost small" data-skip="${i}">${tx('imp_skip')}</button></div>
      </article>`).join('')}
      <button class="btn ghost" id="impAll">${tx('imp_save_all')}</button>`;
    const saveRow = async (i) => {
      const r = rows[i], card = $(`[data-i="${i}"]`, host);
      if (!card || card.dataset.done) return;
      const btn = $('[data-save]', card); btn.disabled = true;
      try {
        const r2 = await saveVisit({ client_id: C.uid(), transcript: r.row_text || '', language: 'en-IN', fields: r.fields,
          beneficiary_id: r.match?.id || null, recorded_at: recordedAt(r.date), source: 'import' });
        card.dataset.done = '1'; $('.imp-actions', card).innerHTML = `<span class="pill ok">${icon('check', 'tiny')} ${esc(r2.queued ? tx('imp_queued') : tx('imp_saved'))}</span>`;
      } catch (err) { btn.disabled = false; fail(err); }
    };
    host.addEventListener('click', async (e) => {
      const s = e.target.closest('[data-save]'), k = e.target.closest('[data-skip]');
      if (s) saveRow(+s.dataset.save);
      if (k) { const card = $(`[data-i="${k.dataset.skip}"]`, host); card.dataset.done = '1'; $('.imp-actions', card).innerHTML = `<span class="pill">${tx('imp_skipped')}</span>`; }
      if (e.target.closest('#impAll')) for (const c of $$('.imp-row', host)) if (!c.dataset.done) await saveRow(+c.dataset.i);
    });
  }
}

// ------------------------------------------------------------------ supervisor additions
export async function supervisorExtras(host) {
  const { esc, icon } = C;
  const [vil, dig, aud] = await Promise.all([
    api('/api/supervisor/villages').catch(() => null),
    api(`/api/supervisor/digest?lang=${getLang()}&days=7`).catch(() => null),
    api('/api/audit?limit=30').catch(() => null)]);
  if (!host.isConnected) return;
  const maxA = Math.max(1, ...(vil || []).map((v) => v.attention));
  host.innerHTML = `
    ${dig ? `<section class="ins-card digest"><h3>${icon('message-circle', 'tiny')} ${tx('dig_title')} <small>${esc(tx('dig_days', { n: 7 }))}</small></h3>
      <p class="digest-text">${esc(dig.text)}</p><p class="fine">${tx('dig_note')}</p>
      <div class="profile-actions"><button class="btn ghost small" data-x="copy">${tx('dig_copy')}</button>
      <a class="btn ghost small" target="_blank" rel="noopener" href="${esc(C.waLink('', dig.text))}">${icon('send', 'tiny')} ${tx('dig_wa')}</a></div></section>` : ''}
    ${vil ? `<section class="ins-card"><h3>${icon('map-pin', 'tiny')} ${tx('vil_title')}</h3>
      ${vil.length ? vil.map((v) => `<div class="vil"><div class="bar"><span>${esc(v.village)}</span><i style="--w:${(v.attention / maxA) * 100}%"></i><b>${v.attention}</b></div>
        <p class="fine">${esc([`${v.workers.length} ${tx('vil_workers')}`, `${v.open_referrals} ${tx('vil_referrals')}`, v.stale_referrals ? `${v.stale_referrals} ${tx('vil_stale')}` : '',
          v.overdue_visits ? `${v.overdue_visits} ${tx('vil_overdue')}` : '', v.vaccines_overdue ? `${v.vaccines_overdue} ${tx('vil_vaccines')}` : '',
          v.care_gaps ? `${v.care_gaps} ${tx('vil_gaps')}` : '', `${v.visits_7d} ${tx('vil_visits')}`].filter(Boolean).join(' · '))}</p></div>`).join('') : `<p class="note">${tx('vil_none')}</p>`}</section>` : ''}
    ${aud ? `<details class="ins-card audit"><summary><strong>${icon('history', 'tiny')} ${tx('aud_title')}</strong> <small>${esc(tx('aud_more', { n: aud.length }))}</small></summary>
      <p class="fine">${tx('aud_sub')}</p>
      ${aud.length ? `<ul class="audit-list">${aud.map((a) => `<li><time>${esc(new Date(a.at).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }))}</time> <b>${esc(a.action)}</b> <small>${esc(a.actor || '')}</small></li>`).join('')}</ul>` : `<p class="note">${tx('aud_none')}</p>`}</details>` : ''}`;
  host.querySelector('[data-x="copy"]')?.addEventListener('click', async (e) => {
    try { await navigator.clipboard.writeText(dig.text); e.target.textContent = tx('dig_copied'); } catch { /* no clipboard permission */ }
  });
}
