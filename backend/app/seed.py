"""Sample data so the briefing, registers and supervisor view are meaningful on first launch.
Dates are relative to today, so the demo is always current. All people are fictional."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import childcare, security, store

# Demo contact number: every demo family and the supervisor point here so WhatsApp alerts
# can be tried end to end. Override with ALERT_WHATSAPP_NUMBER.
DEMO_PHONE = store.DEMO_PHONE

USERS = [
    ("w_asha", "Asha Devi", "worker", "Rampur", "1111", "hi-IN", DEMO_PHONE, "s_meera"),
    ("w_kavita", "Kavita Pawar", "worker", "Shirur", "2222", "mr-IN", DEMO_PHONE, "s_meera"),
    ("s_meera", "Dr. Meera Iyer", "supervisor", "PHC Rampur", "9999", "en-IN", DEMO_PHONE, None),
]

# Demo PINs, shown on the sign-in screen only while BOLTI_DEMO is on. The database keeps only hashes.
DEMO_PINS = {u[0]: u[4] for u in USERS}

BENEFICIARIES = [
    # id, worker, name, latin, kind, months, child_age, husband, phone
    ("b_sunita", "w_asha", "Sunita Devi", "Sunita Devi", "pregnant", 6.0, None, "Ramesh", DEMO_PHONE),
    ("b_seema", "w_asha", "Seema Kumari", "Seema Kumari", "pregnant", 4.0, None, "Suresh", DEMO_PHONE),
    ("b_rekha", "w_asha", "Rekha Yadav", "Rekha Yadav", "pregnant", 8.0, None, "Mahesh", DEMO_PHONE),
    ("b_anita", "w_asha", "Anita Kushwaha", "Anita Kushwaha", "pregnant", 3.0, None, "Dinesh", DEMO_PHONE),
    ("b_ravi", "w_asha", "Ravi (son of Pooja)", "Ravi", "child", None, 9, None, DEMO_PHONE),
    ("b_shobha", "w_kavita", "Shobha Jadhav", "Shobha Jadhav", "pregnant", 5.0, None, "Vijay", DEMO_PHONE),
    ("b_priya", "w_kavita", "Priya More", "Priya More", "pregnant", 7.0, None, "Sachin", DEMO_PHONE),
    # Added for the voice demo: a new registration, a late-term case with a fresh danger sign, and a Kavita case.
    ("b_gita", "w_asha", "Gita Sharma", "Gita Sharma", "pregnant", 2.0, None, "Anil", DEMO_PHONE),
    ("b_meena", "w_asha", "Meena Bai", "Meena Bai", "pregnant", 9.0, None, "Kishan", DEMO_PHONE),
    ("b_lata", "w_kavita", "Lata Pawar", "Lata Pawar", "pregnant", 1.5, None, "Ganesh", DEMO_PHONE),
]

# Fictional demo addresses (house, lane, village). Real deployments store the family's own address.
ADDRESSES = {
    "b_sunita": "House 14, near Government School, Rampur ward 2",
    "b_seema": "House 3, Kumhar mohalla, Rampur",
    "b_rekha": "House 27, Yadav tola, Rampur",
    "b_anita": "House 8, Kushwaha gali, Rampur",
    "b_ravi": "House 5, Pooja's house, Rampur ward 1",
    "b_gita": "House 19, Chamar basti, Rampur",
    "b_meena": "House 2, Tanki mohalla, Rampur",
    "b_shobha": "Plot 44, Jadhav wadi, Shirur",
    "b_priya": "Room 6, Station road, Shirur",
    "b_lata": "Plot 9, Pawar nagar, Shirur",
}

# (beneficiary, days_ago, transcript, language, fields)
VISITS = [
    ("b_sunita", 61, "Sunita, four months, BP 112 by 74, gave 30 iron tablets.", "en-IN",
     {"patient_name": "Sunita", "pregnancy_months": 4, "systolic": 112, "diastolic": 74, "weight_kg": 52, "hemoglobin": 11.2,
      "symptoms": [], "medicines": [{"name": "Iron (IFA) tablets", "quantity": 30}]}),
    ("b_rekha", 37, "Rekha seven months, BP 110 by 72, weight 58, iron 30 given.", "en-IN",
     {"patient_name": "Rekha", "pregnancy_months": 7, "systolic": 110, "diastolic": 72, "weight_kg": 58, "hemoglobin": 10.8,
      "symptoms": [], "medicines": [{"name": "Iron (IFA) tablets", "quantity": 30}]}),
    ("b_rekha", 23, "Rekha seven months, BP 118 by 78, weight 59.", "en-IN",
     {"patient_name": "Rekha", "pregnancy_months": 7, "systolic": 118, "diastolic": 78, "weight_kg": 59, "hemoglobin": 10.9,
      "symptoms": [], "medicines": []}),
    ("b_sunita", 31, "Sunita, five months, BP 124 by 82, iron tablets thirty given.", "en-IN",
     {"patient_name": "Sunita", "pregnancy_months": 5, "systolic": 124, "diastolic": 82, "weight_kg": 54, "hemoglobin": 11.0,
      "symptoms": [], "medicines": [{"name": "Iron (IFA) tablets", "quantity": 30}]}),
    ("b_seema", 12, "सीमा चार महीने, बीपी 110 बटा 70, कैल्शियम की गोली दी", "hi-IN",
     {"patient_name": "सीमा", "patient_name_latin": "Seema", "pregnancy_months": 4, "systolic": 110, "diastolic": 70, "weight_kg": 56, "hemoglobin": 10.5,
      "symptoms": [], "medicines": [{"name": "Calcium tablets", "quantity": 30}]}),
    ("b_seema", 1, "सीमा को बहुत तेज़ सिरदर्द है और धुंधला दिख रहा है, बीपी 134 बटा 88", "hi-IN",
     {"patient_name": "सीमा", "patient_name_latin": "Seema", "pregnancy_months": 4, "systolic": 134, "diastolic": 88, "weight_kg": 56, "hemoglobin": 10.4,
      "symptoms": ["severe_headache", "blurred_vision"], "medicines": []}),
    ("b_rekha", 9, "Rekha eight months, BP 128 by 84, weight 61, feeling dizzy sometimes.", "en-IN",
     {"patient_name": "Rekha", "pregnancy_months": 8, "systolic": 128, "diastolic": 84, "weight_kg": 61, "hemoglobin": 11.1,
      "symptoms": ["dizziness"], "medicines": []}),
    ("b_ravi", 33, "Ravi nine months old, weight 7.8 kg, MUAC 12.8.", "en-IN",
     {"patient_name": "Ravi", "beneficiary_type": "child", "child_age_months": 8, "weight_kg": 7.8, "muac_cm": 12.8,
      "symptoms": [], "medicines": []}),
    ("b_priya", 3, "प्रिया सात महिने, बीपी 118 बाय 76, आयर्न गोळ्या दिल्या", "mr-IN",
     {"patient_name": "प्रिया", "patient_name_latin": "Priya", "pregnancy_months": 7, "systolic": 118, "diastolic": 76, "weight_kg": 57, "hemoglobin": 11.6,
      "symptoms": [], "medicines": [{"name": "Iron (IFA) tablets", "quantity": 30}]}),
    ("b_shobha", 3, "शोभा पाच महिने, हिमोग्लोबिन साडेसहा, खूप अशक्तपणा, दम लागतो", "mr-IN",
     {"patient_name": "शोभा", "patient_name_latin": "Shobha", "pregnancy_months": 5, "weight_kg": 48, "hemoglobin": 6.5,
      "symptoms": ["weakness", "breathlessness"], "medicines": [{"name": "Iron (IFA) tablets", "quantity": 60}]}),
    ("b_gita", 9, "Gita two months, BP 108 by 68, weight 50.", "en-IN",
     {"patient_name": "Gita", "pregnancy_months": 2, "systolic": 108, "diastolic": 68, "weight_kg": 50, "hemoglobin": 11.8,
      "symptoms": [], "medicines": []}),
    # Diya: a drop in weight shows the growth check. Two weighings a month apart.
    ("b_diya", 40, "Diya three months old, weight 5.6 kg.", "en-IN",
     {"patient_name": "Diya", "beneficiary_type": "child", "child_age_months": 3, "weight_kg": 5.6, "symptoms": [], "medicines": []}),
    ("b_diya", 6, "Diya four months old, weight 5.2 kg.", "en-IN",
     {"patient_name": "Diya", "beneficiary_type": "child", "child_age_months": 4, "weight_kg": 5.2, "symptoms": [], "medicines": []}),
    ("b_meena", 2, "Meena nine months, BP 150 by 98, severe headache since morning.", "en-IN",
     {"patient_name": "Meena", "pregnancy_months": 9, "systolic": 150, "diastolic": 98, "weight_kg": 63, "hemoglobin": 10.2,
      "symptoms": ["severe_headache"], "medicines": []}),
]


# Children added to show vaccines, postnatal visits and growth. All fictional.
# (id, worker, name, latin, kind, dob_days_ago, mother_id, delivered_days_ago)
EXTRA_PEOPLE = [
    ("b_kiran", "w_asha", "Kiran Bai", "Kiran Bai", "postnatal", None, None, 9),
    ("b_baby_kiran", "w_asha", "Baby of Kiran Bai", "Baby of Kiran Bai", "newborn", 9, "b_kiran", 9),
    ("b_diya", "w_asha", "Diya (daughter of Rani)", "Diya", "child", 115, None, None),
]
EXTRA_ADDRESSES = {"b_kiran": "House 11, Maurya tola, Rampur", "b_baby_kiran": "House 11, Maurya tola, Rampur",
                   "b_diya": "House 21, Lohar gali, Rampur"}


def seed(force: bool = False) -> None:
    conn = store.db()
    if not force and conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        return
    if force:
        store.reset()
        conn = store.db()
    for u in USERS:
        conn.execute("INSERT INTO users(id,name,role,village,pin,language,phone,supervisor_id) VALUES (?,?,?,?,?,?,?,?)",
                     (*u[:4], security.hash_pin(u[4]), *u[5:]))
    now = datetime.now(timezone.utc)
    for bid, wid, name, latin, kind, months, age, husband, phone in BENEFICIARIES:
        conn.execute("INSERT INTO beneficiaries (id,worker_id,name,name_latin,kind,village,phone,husband,pregnancy_months,"
                     "months_recorded_on,child_age_months,last_visit_at,created_at,address,consent_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            bid, wid, name, latin, kind, "Rampur" if wid == "w_asha" else "Shirur", phone, husband, months,
            (now - timedelta(days=40)).date().isoformat() if months else None, age, None,
            store.iso(now - timedelta(days=60)), ADDRESSES.get(bid), store.iso(now - timedelta(days=60))))
    conn.execute("UPDATE beneficiaries SET dob=? WHERE id='b_ravi'", ((now - timedelta(days=274)).date().isoformat(),))
    for bid, wid, name, latin, kind, dob_ago, mother, deliv_ago in EXTRA_PEOPLE:
        dob = (now - timedelta(days=dob_ago)).date().isoformat() if dob_ago else None
        delivered = (now - timedelta(days=deliv_ago)).date().isoformat() if deliv_ago else None
        conn.execute("INSERT INTO beneficiaries (id,worker_id,name,name_latin,kind,village,phone,husband,pregnancy_months,"
                     "months_recorded_on,child_age_months,last_visit_at,created_at,address,dob,consent_at,mother_id,delivered_on,delivery) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            bid, wid, name, latin, kind, "Rampur", DEMO_PHONE, None, None, None, round(dob_ago / 30.44, 1) if dob_ago else None, None,
            store.iso(now - timedelta(days=(deliv_ago or dob_ago or 30) + 5)), EXTRA_ADDRESSES[bid], dob, store.iso(now - timedelta(days=60)),
            mother, delivered, '{"place": "institution", "outcome": "live_birth"}' if delivered else None))
    conn.commit()
    for bid, upto in {"b_baby_kiran": 0, "b_diya": 70, "b_ravi": 98}.items():  # doses already given, by age in days
        dob = conn.execute("SELECT dob FROM beneficiaries WHERE id=?", (bid,)).fetchone()["dob"]
        for d in childcare.DOSES:
            if d["due_days"] <= upto:
                conn.execute("INSERT OR IGNORE INTO vaccinations (id,beneficiary_id,worker_id,code,given_on,visit_id,created_at) VALUES (?,?,?,?,?,?,?)",
                             (f"vx_seed_{bid}_{d['code']}", bid, "w_asha", d["code"],
                              (datetime.fromisoformat(dob) + timedelta(days=d["due_days"])).date().isoformat(), None, store.iso(now)))
    conn.commit()
    for i, (bid, days, transcript, lang, fields) in enumerate(VISITS):
        wid = next(b[1] for b in [*BENEFICIARIES, *EXTRA_PEOPLE] if b[0] == bid)
        store.save_visit(wid, {"client_id": f"seed-{i}", "beneficiary_id": bid, "transcript": transcript,
                               "language": lang, "fields": fields, "source": "seed"},
                         when=now - timedelta(days=days, hours=2))
    shobha = next(a for a in store.list_alerts() if a["beneficiary_id"] == "b_shobha")
    store.update_alert(shobha["id"], "contacted", "s_meera", "Called Kavita. 108 ambulance arranged for tomorrow 9 am.")
