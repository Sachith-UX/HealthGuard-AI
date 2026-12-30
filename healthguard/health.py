"""Health guidance: which check-ups to consider, food and movement ideas, and personal trends.

Each rule names where it comes from. This is general information, never a diagnosis.
"""
from statistics import median

SOURCES = {
    "who_activity": ("WHO guidelines on physical activity and sedentary behaviour, 2020", "https://www.who.int/news-room/fact-sheets/detail/physical-activity"),
    "who_diet": ("WHO healthy diet fact sheet", "https://www.who.int/news-room/fact-sheets/detail/healthy-diet"),
    "efsa_water": ("EFSA adequate intakes for water, 2010", "https://pmc.ncbi.nlm.nih.gov/articles/PMC4713949/"),
    "aao_screen": ("American Academy of Ophthalmology, screen use", "https://www.aao.org/eye-health/tips-prevention/computer-usage"),
    "uspstf_bp": ("USPSTF, blood pressure screening", "https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/hypertension-in-adults-screening"),
    "uspstf_glucose": ("USPSTF, prediabetes and type 2 diabetes screening", "https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/screening-for-prediabetes-and-type-2-diabetes"),
    "nice_weight": ("NICE guideline NG246, overweight and obesity", "https://www.nice.org.uk/guidance/ng246"),
    "screening": ("HealthGuard live screening. Experimental, not a diagnosis", ""),
    "general": ("Common clinical advice. Your doctor decides what fits you", ""),
}


def body_numbers(p):
    h, w, waist = p.get("height_cm"), p.get("weight_kg"), p.get("waist_cm")
    if p.get("pregnant") or not h:
        return {"bmi": None, "band": None, "waist_ratio": None, "waist_band": None}
    bmi = round(w / (h / 100) ** 2, 1) if w else None
    over, obese = (23, 27.5) if p.get("asian_cutoffs") else (25, 30)
    band = None
    if bmi:
        band = "below" if bmi < 18.5 else "healthy" if bmi < over else "above" if bmi < obese else "high"
    ratio = round(waist / h, 2) if waist and not (bmi and bmi >= 35) else None
    waist_band = None if ratio is None else "healthy" if ratio < 0.5 else "raised" if ratio < 0.6 else "high"
    return {"bmi": bmi, "band": band, "waist_ratio": ratio, "waist_band": waist_band}


def water_goal(settings):
    """EFSA fluid share: 1.6 L for women, 2.0 L for men, +0.3 L in pregnancy. None on a fluid limit."""
    p = settings["profile"]
    if p.get("fluid_limit"):
        return None
    if settings.get("water_goal_ml"):
        return settings["water_goal_ml"]
    return {"female": 1600, "male": 2000}.get(p.get("sex"), 1800) + (300 if p.get("pregnant") else 0)


# Self-check ---------------------------------------------------------------
# level: emergency > urgent > soon > routine
QUESTIONS = [
    {"area": "Get help now", "items": [
        ("face_droop", "One side of the face suddenly drooping, sudden arm weakness, or sudden trouble speaking"),
        ("chest_pain", "Chest pain or pressure, or serious trouble breathing"),
        ("worst_headache", "A sudden, severe headache unlike any before"),
        ("sudden_vision", "Sudden loss of vision, or new flashes and a curtain over your sight")]},
    {"area": "Eyes", "items": [
        ("red_pain", "Red eye with pain, or red eye with blurred vision"),
        ("yellow", "The whites of the eyes or the skin look yellow"),
        ("tired_eyes", "Tired, dry or burning eyes most days"),
        ("blurry", "Blurry vision or headaches after screen work")]},
    {"area": "Skin", "items": [
        ("mole", "A mole or spot that is new, growing, bleeding, or changing shape or colour"),
        ("sore", "A sore that has not healed in 4 weeks"),
        ("pale", "Unusually pale skin, along with tiredness"),
        ("dark_folds", "Dark, velvety patches on the neck or armpits")]},
    {"area": "Tongue and mouth", "items": [
        ("mouth_patch", "A mouth ulcer, lump, or red or white patch lasting more than 3 weeks"),
        ("smooth_tongue", "A sore, smooth, very red tongue"),
        ("gums", "Bleeding gums or a toothache"),
        ("dry_mouth", "A dry mouth most days")]},
    {"area": "Hair and nails", "items": [
        ("hair_loss", "Sudden hair loss, or bald patches"),
        ("hair_thin", "Hair slowly thinning, along with feeling cold or tired"),
        ("nails", "Spoon-shaped nails, or a new dark streak under a nail")]},
    {"area": "Body and energy", "items": [
        ("weight_loss", "Losing weight without trying"),
        ("thirst", "Very thirsty and passing urine often"),
        ("tired", "Tired most days for more than 2 weeks"),
        ("snore", "Loud snoring, or waking up gasping or unrefreshed"),
        ("back_pain", "Neck, back or wrist pain that keeps coming back"),
        ("low_mood", "Low mood or worry most days for 2 weeks")]},
]
ADVICE = {
    "face_droop": ("emergency", "These can be signs of a stroke. Call your local emergency number now, even if they pass."),
    "chest_pain": ("emergency", "Call your local emergency number now."),
    "worst_headache": ("emergency", "Call your local emergency number now."),
    "sudden_vision": ("emergency", "Go to emergency or eye casualty now. Fast treatment can save sight."),
    "red_pain": ("urgent", "See an eye doctor today. If you wear contact lenses, take them out."),
    "yellow": ("urgent", "See a doctor today or tomorrow. Yellowing can come from the liver, bile ducts or blood."),
    "tired_eyes": ("routine", "Book an eye test. Until then use the 20-20-20 breaks and blink fully."),
    "blurry": ("routine", "Book an eye test. You may need glasses for screen distance."),
    "mole": ("soon", "Show it to a doctor or skin specialist within 2 weeks. Do not wait for it to hurt."),
    "sore": ("soon", "Have a doctor look at it within 2 weeks."),
    "pale": ("soon", "Ask a doctor about a full blood count and iron test for anaemia."),
    "dark_folds": ("soon", "Ask a doctor about a blood sugar test (HbA1c or fasting glucose)."),
    "mouth_patch": ("soon", "See a dentist or doctor within 2 weeks. It matters more if you smoke, chew betel or tobacco, or drink alcohol."),
    "smooth_tongue": ("soon", "Ask a doctor about blood tests for iron, vitamin B12 and folate."),
    "gums": ("routine", "Book a dental check-up."),
    "dry_mouth": ("routine", "Drink regularly, and ask a doctor or pharmacist whether a medicine or blood sugar could be the cause."),
    "hair_loss": ("soon", "See a doctor. They may check your scalp, thyroid and iron."),
    "hair_thin": ("routine", "Ask a doctor about thyroid (TSH) and iron tests."),
    "nails": ("soon", "Show your nails to a doctor. Iron may need checking, and a new dark streak should always be looked at."),
    "weight_loss": ("soon", "See a doctor within 2 weeks. Unplanned weight loss always deserves a check."),
    "thirst": ("urgent", "Ask for a blood sugar test in the next day or two. Go to emergency if you are also vomiting, drowsy or breathing fast."),
    "tired": ("soon", "See a doctor. Common first tests are a full blood count, iron, thyroid and blood sugar."),
    "snore": ("routine", "Ask a doctor about sleep apnoea, and do not drive when sleepy."),
    "back_pain": ("routine", "Try the desk movements in your plan. See a physiotherapist or doctor if it lasts. Numbness between the legs or loss of bladder control is an emergency."),
    "low_mood": ("soon", "Talk to a doctor, a counsellor or someone you trust. If you might harm yourself, call your local emergency number or a crisis line now."),
}
LEVELS = {"emergency": 0, "urgent": 1, "soon": 2, "routine": 3}


def assess(selected):
    names = {k: text for g in QUESTIONS for k, text in g["items"]}
    out = [{"key": k, "sign": names[k], "level": ADVICE[k][0], "advice": ADVICE[k][1]} for k in selected if k in ADVICE]
    return sorted(out, key=lambda r: LEVELS[r["level"]])


def suggested_checkups(settings, days, self_check=None, screen=None):
    """Check-ups worth asking about, each with its reason. days = recent day summaries."""
    p, body = settings["profile"], body_numbers(settings["profile"])
    age, out = p.get("age"), []

    def add(test, why, source):
        if not any(o["test"] == test for o in out):
            name, url = SOURCES[source]
            out.append({"test": test, "why": why, "source": name, "url": url})

    when = {"emergency": "Go now.", "urgent": "Do this today.", "soon": "Do this in the next 2 weeks.", "routine": "When you can."}
    for o in (screen or {}).get("outcomes", []):
        add(o["test"], f"Your live screening pointed to this: {o['name'].lower()}. {when[o['level']]}", "screening")
    heavy = body["band"] in ("above", "high") or body["waist_band"] in ("raised", "high")
    if p.get("high_bp"):
        add("Blood pressure", "You told us you have high blood pressure. Check as often as your doctor asked.", "general")
    elif age and (age >= 40 or heavy):
        add("Blood pressure", "Yearly is advised from age 40, or earlier if you are at higher risk.", "uspstf_bp")
    elif age:
        add("Blood pressure", "Every 3 to 5 years is advised at 18 to 39 if earlier readings were normal.", "uspstf_bp")
    if p.get("diabetes"):
        add("Diabetes review and eye screening", "You told us you have diabetes. Keep your regular reviews and yearly eye check.", "general")
    elif not p.get("pregnant") and age and 35 <= age <= 70 and body["band"] in ("above", "high"):
        add("Blood sugar (HbA1c or fasting glucose)", "Advised at 35 to 70 when BMI is above the healthy range.", "uspstf_glucose")
    elif p.get("family_diabetes"):
        add("Blood sugar (HbA1c or fasting glucose)", "Diabetes in the family raises your risk. Ask when to start testing.", "general")
    if body["waist_band"] in ("raised", "high"):
        add("Heart and metabolic check (blood pressure, blood sugar, cholesterol)",
            f"Your waist is {body['waist_ratio']} of your height. A ratio of 0.5 or more points to higher risk.", "nice_weight")
    if body["band"] == "below":
        add("General check with a doctor", "Your BMI is below 18.5. A doctor can look for a cause and help safely.", "general")
    if p.get("smoker"):
        add("Help to stop smoking, and a mouth check", "Stopping helps at any age. Ask your doctor what support is available.", "general")

    seen = [d for d in days if d.get("tracked")]
    low_blink = [d for d in seen if d["blink_rate"] is not None and d["blink_rate"] < settings["min_blinks"]]
    if len(low_blink) >= 3:
        add("Eye test", f"Your blink rate was low on {len(low_blink)} recent days, which can go with dry, strained eyes.", "aao_screen")
    elif age and age >= 40:
        add("Eye test", "A full eye exam is advised around age 40, and sooner if you notice changes.", "aao_screen")
    sleepy = [d for d in seen if (d["long_closed_pct"] or 0) > 10 or d["yawns"] >= 6]
    if len(sleepy) >= 3:
        add("Talk to a doctor about sleep and tiredness", f"Signs of sleepiness were seen on {len(sleepy)} recent days.", "general")
    for r in assess((self_check or {}).get("selected", [])):
        if r["level"] in ("soon", "routine"):
            add(r["sign"], r["advice"], "general")
    add("Dental check-up", "Go as often as your dentist advises, even with no pain.", "general")
    return out


# Food and movement ----------------------------------------------------------
MENU = {
    "Breakfast": [("Oats with banana and nuts", "vegan"), ("Boiled chickpeas or mung beans with coconut and fruit", "vegan"),
                  ("Eggs with wholegrain bread and tomato", "vegetarian"), ("Plain yoghurt with fruit and seeds", "vegetarian")],
    "Lunch": [("Red or brown rice, lentil curry and two vegetables", "vegan"), ("Bean and vegetable wrap with salad", "vegan"),
              ("Rice, fish curry, greens and a salad", "any"), ("Grilled chicken, vegetables and wholegrain bread", "any")],
    "Snack": [("Fresh fruit", "vegan"), ("A small handful of unsalted nuts", "vegan"),
              ("Carrot and cucumber sticks", "vegan"), ("Plain yoghurt", "vegetarian")],
    "Dinner": [("Vegetable and lentil soup with wholegrain bread", "vegan"), ("Stir-fried vegetables with tofu", "vegan"),
               ("Baked fish with vegetables", "any"), ("Vegetable omelette with salad", "vegetarian")],
}
ALLOWED = {"vegan": {"vegan"}, "vegetarian": {"vegan", "vegetarian"}, "any": {"vegan", "vegetarian", "any"}}


def menu_for(diet, day_number):
    ok = ALLOWED.get(diet, ALLOWED["any"])
    out = []
    for i, (meal, options) in enumerate(MENU.items()):
        fits = [n for n, d in options if d in ok]
        out.append({"meal": meal, "food": fits[(day_number + i) % len(fits)]})
    return out


def food_tips(settings, today):
    p, tips = settings["profile"], []
    left = max(0, 5 - today["veg"])
    tips.append(f"{left:g} more portions of fruit or vegetables today would reach the WHO goal of 400 g, about 5 portions."
                if left else "You reached 5 portions of fruit and vegetables today.")
    if today["sweet"] >= 2:
        tips.append("That is a few sweet items today. WHO advises keeping free sugars under 10% of energy.")
    if p.get("high_bp"):
        tips.append("With high blood pressure, salt matters most: go easy on pickles, dried fish, sauces and packet snacks.")
    else:
        tips.append("Keep salt under 5 g a day, about one teaspoon, including what is already in packet foods.")
    if p.get("diabetes"):
        tips.append("With diabetes, follow the meal plan from your doctor or dietitian ahead of the ideas here.")
    if p.get("pregnant"):
        tips.append("In pregnancy, check foods to avoid and supplements with your midwife or doctor.")
    if p.get("fluid_limit"):
        tips.append("Water reminders are off because you have a fluid limit. Follow your doctor's amount.")
    return tips


MOVES = [
    {"name": "Look far away", "for": "eyes", "seconds": 20, "how": "Look at something about 6 metres away. Blink slowly."},
    {"name": "Neck side stretch", "for": "neck", "seconds": 30, "how": "Lower one ear towards the shoulder. Hold, then change sides halfway."},
    {"name": "Shoulder rolls", "for": "neck", "seconds": 30, "how": "Roll both shoulders slowly backwards in big circles."},
    {"name": "Chest opener", "for": "posture", "seconds": 30, "how": "Clasp your hands behind you, lift your chest and breathe."},
    {"name": "Chin tuck", "for": "posture", "seconds": 30, "how": "Slide your chin straight back, hold 5 seconds, relax and repeat."},
    {"name": "Wrist stretch", "for": "hands", "seconds": 30, "how": "Arm out, palm up. Gently pull the fingers back. Change hands halfway."},
    {"name": "Sit to stand", "for": "legs", "seconds": 45, "how": "Stand up from the chair and sit down slowly, without using your hands if you can."},
    {"name": "Calf raises", "for": "legs", "seconds": 45, "how": "Hold the desk, rise onto your toes and lower slowly."},
    {"name": "Walk on the spot", "for": "heart", "seconds": 60, "how": "Lift your knees and swing your arms."},
]


def moves_for(today):
    first = []
    if (today["blink_rate"] or 99) < 10:
        first.append("eyes")
    if (today["posture_bad_pct"] or 0) > 40:
        first += ["posture", "neck"]
    if today["screen_min"] > 240:
        first += ["legs", "heart"]
    return sorted(MOVES, key=lambda m: first.index(m["for"]) if m["for"] in first else 9)


# Learning what is normal for this person --------------------------------------
METRICS = {
    "screen_min": ("Screen time", 45), "phone_min": ("Phone time", 10), "blink_rate": ("Blink rate", 2),
    "distance_cm": ("Distance from the screen", 4), "posture_bad_pct": ("Time slouching", 10),
    "long_closed_pct": ("Long eye closures", 2), "water_ml": ("Water", 300),
}


def personal_baseline(days, min_days=7):
    """Median and spread (MAD) per metric. One odd day cannot distort them."""
    out = {}
    for key, (label, floor) in METRICS.items():
        vals = [d[key] for d in days if d["tracked"] >= 60 and d[key] is not None]
        if len(vals) >= min_days:
            mid = median(vals)
            spread = max(1.4826 * median(abs(v - mid) for v in vals), floor)
            out[key] = {"label": label, "usual": round(mid, 1), "spread": round(spread, 2)}
    return out


def unusual(day, baseline, limit=2.5):
    """Metrics on a finished day that sit far outside this person's normal range."""
    out = []
    for key, b in baseline.items():
        v = day.get(key)
        if v is not None and day["tracked"] >= 60 and abs(v - b["usual"]) / b["spread"] > limit:
            out.append({"key": key, "label": b["label"], "value": v, "usual": b["usual"],
                        "direction": "higher" if v > b["usual"] else "lower"})
    return out


# The 3D body ------------------------------------------------------------------
SIGN_PART = {"red_eye": "eyes", "cloudy_pupil": "eyes", "growth": "eyes", "lid_swelling": "eyes", "yellow_deposit": "eyes"}


def body_map(day, settings, streak, coughs_hour, sneezes_hour, night_h, exercise_week, overdue_meal, last_meal, signs=()):
    """What each body part shows. level: act > watch > good > unknown. These are habits, never a diagnosis.

    last_meal: a clock time as text, or None. signs: names from the daily eye and skin check, as {key: name}.
    """
    out = []

    def add(part, name, level, value, tip):
        out.append({"part": part, "name": name, "level": level, "value": value, "tip": tip})

    eye_sign = next((n for k, n in signs.items() if SIGN_PART.get(k) == "eyes"), None)
    blink = day["blink_rate"]
    if eye_sign:
        add("eyes", "Eyes", "act", "Possible sign", f"{eye_sign}, seen on more than one day. Open Check-up for a closer look.")
    elif blink is None:
        add("eyes", "Eyes", "unknown", "Learning", "Needs about 2 minutes of clear face view.")
    else:
        low = blink < settings["min_blinks"]
        add("eyes", "Eyes", "watch" if low else "good", f"{blink:g} blinks/min", "Blink fully and look far away for 20 seconds." if low else "Blinking comfortably.")

    slept = day["sleep_h"] or night_h
    sleepy = (day["long_closed_pct"] or 0) > 10
    tired = sleepy or day["yawns"] >= 4 or (day["sleep_h"] is not None and day["sleep_h"] < 6)
    value = "Looks sleepy" if sleepy else f"{day['yawns']} yawns" if day["yawns"] >= 4 else f"{day['sleep_h']:g} h sleep" if day["sleep_h"] else f"{night_h:g} h away overnight" if night_h else "No sleep data"
    add("head", "Rest", "act" if sleepy else "watch" if tired else "good" if slept else "unknown", value,
        "Take a real break, and do not drive while sleepy." if tired else "No sign of sleepiness." if slept else "Say: I slept 7 hours.")

    n = day["sneezes"]
    add("nose", "Nose", "unknown" if not settings["mic_enabled"] and not n else "watch" if sneezes_hour >= 4 or n >= 10 else "good",
        f"{n} sneeze{'' if n == 1 else 's'}" if settings["mic_enabled"] or n else "Mic is off", "Dust or pollen can do this. Air the room." if n >= 4 else "Counted by sound.")
    n = day["coughs"]
    add("throat", "Throat", "unknown" if not settings["mic_enabled"] and not n else "act" if n >= 40 else "watch" if coughs_hour >= 6 or n >= 15 else "good",
        f"{n} cough{'' if n == 1 else 's'}" if settings["mic_enabled"] or n else "Mic is off", "Have a warm drink. See a doctor if it lasts over 3 weeks." if n >= 15 else "Counted by sound.")

    slouch = day["posture_bad_pct"]
    add("neck", "Neck and shoulders", "unknown" if slouch is None else "act" if slouch > 65 else "watch" if slouch > 40 else "good",
        "Not in view" if slouch is None else f"{slouch}% slouching", "Your shoulders need to be in view." if slouch is None else "Sit tall and raise the screen to eye level." if slouch > 40 else "Mostly upright.")

    left = settings["move_break_min"] - streak
    add("back", "Back and legs", "act" if left <= -20 else "watch" if left <= 0 else "good", f"{streak} min sitting" if streak else "On a break",
        "Stand up and walk for a few minutes." if left <= 0 else f"Next stretch in {left} min.")
    add("heart", "Activity", "good" if exercise_week >= 150 else "watch", f"{exercise_week:g} of 150 min", "Per week. Say: I walked 20 minutes.")
    add("stomach", "Food", "watch" if overdue_meal else "good" if last_meal else "unknown", f"{overdue_meal.capitalize()} is due" if overdue_meal else f"Last at {last_meal}" if last_meal else "No meal yet",
        "Take a proper break and eat." if overdue_meal else f"{day['veg']:g} of 5 fruit and veg today.")
    phone = day["phone_min"]
    add("hands", "Phone", "watch" if phone > 90 else "good", f"{round(phone)} min", "Rest your thumbs and wrists." if phone > 90 else "Phone in view today.")
    return out


def scan_result(looks, earlier):
    """Compares a guided scan with the person's earlier scans in similar light."""
    if not looks:
        return {"ok": False, "message": "Your face was not clear enough. Face a window or lamp, look at the camera and try again."}
    if not 60 <= looks["brightness"] <= 215:
        return {"ok": False, "message": "The light is too dark or too bright. Face a soft light and try again."}
    like = [e["looks"] for e in earlier if e.get("looks") and abs(e["looks"]["brightness"] - looks["brightness"]) <= 25]
    if len(like) < 5:
        return {"ok": True, "message": f"Saved. After {5 - len(like)} more checks in similar light, eye and cheek colour will be compared with your usual."}
    notes = []
    for key, label, floor in (("eye_redness", "Your eyes look redder than usual. Rest them, and see an eye doctor if there is pain or blurred vision.", 2.0),
                              ("eye_yellow", "The whites of your eyes look more yellow than usual. If that is still so in daylight, see a doctor today or tomorrow.", 3.0),
                              ("skin_redness", "Your cheeks look redder than usual. Heat, sun, exercise or irritation can do this.", 2.5)):
        vals = [x[key] for x in like if key in x]
        if len(vals) < 5 or key not in looks:
            continue
        mid = median(vals)
        if looks[key] - mid > 2.5 * max(1.4826 * median(abs(v - mid) for v in vals), floor):
            notes.append(label)
    return {"ok": True, "message": " ".join(notes) or "Eye and cheek colour look like your usual."}
