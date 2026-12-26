"""Section C scoring for the faculty self-appraisal form."""
import math


ITEM_MAXIMUMS = {
    "2.1": 25,
    "2.2": 5,
    "2.3": 10,
    "2.4": 15,
    "2.5": 5,
    "2.6": 5,
    "2.7": 25,
    "2.8": 25,
}
MAX_SECTION_C = sum(ITEM_MAXIMUMS.values())

ROW_COUNTS = {
    "nptel": 5,
    "training": 5,
    "guidance": 5,
    "fdp": 5,
    "mooc": 5,
    "membership": 4,
    "admin": 8,
    "collaboration": 8,
}


def empty_section_c_data():
    fields = {
        "nptel": ("title", "provider", "weeks", "distinction", "link"),
        "training": ("title", "provider", "duration", "unit", "ratified", "link"),
        "guidance": ("competition", "category", "outcome", "link"),
        "fdp": ("title", "organizer", "days", "mode", "external", "link"),
        "mooc": ("title", "platform", "link", "score"),
        "membership": ("organization", "type", "grade", "position", "points"),
        "admin": ("activity", "link", "level"),
        "collaboration": ("activity", "date", "category", "iqac_approved", "link"),
    }
    return {
        key: [dict.fromkeys(field_names, "") for _ in range(count)]
        for key, count in ROW_COUNTS.items()
        for field_names in (fields[key],)
    }


def section_c_data_from_form(form):
    data = empty_section_c_data()
    for group, rows in data.items():
        for index, row in enumerate(rows):
            row.update({key: _text(form, f"{group}_{key}", index) for key in row})
    return data


def _text(form, name, index):
    return (form.get(f"{name}_{index}", "") or "").strip()


def _number(value, label, minimum=0, maximum=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Enter a valid number for {label}.")
    if not math.isfinite(number) or number < minimum or (maximum is not None and number > maximum):
        if maximum is None:
            raise ValueError(f"{label} cannot be below {minimum}.")
        raise ValueError(f"{label} must be between {minimum} and {maximum}.")
    return number


def _row_is_filled(row):
    return any(str(value).strip() for value in row.values())


def calculate_section_c(form):
    """Read fixed rubric rows, calculate per-item scores, and return saved data."""
    data = section_c_data_from_form(form)
    scores = {}

    nptel_total = 0
    for index, row in enumerate(data["nptel"]):
        row.update({key: _text(form, f"nptel_{key}", index) for key in row})
        if not _row_is_filled(row):
            row["score"] = 0
            continue
        if not row["title"] or not row["provider"] or not row["weeks"]:
            raise ValueError("Complete the title, provider, and duration for each NPTEL course.")
        weeks = _number(row["weeks"], "NPTEL duration")
        base = 18 if weeks >= 12 else 12 if weeks >= 8 else 6 if weeks >= 4 else 0
        bonus = {"elite": 3, "silver": 5, "gold": 7}.get(row["distinction"].lower(), 0)
        row["score"] = base + bonus if base else 0
        nptel_total += row["score"]
    scores["2.1"] = round(min(nptel_total, 25), 2)

    training_total = 0
    for index, row in enumerate(data["training"]):
        row.update({key: _text(form, f"training_{key}", index) for key in row})
        if not _row_is_filled(row):
            row["score"] = 0
            continue
        if not row["title"] or not row["provider"] or not row["duration"] or row["unit"] not in {"hours", "weeks"}:
            raise ValueError("Complete the title, provider, duration, and unit for each training entry.")
        if row["ratified"] not in {"yes", "no"}:
            raise ValueError("Choose whether IQAC ratified each training entry.")
        duration = _number(row["duration"], "Training duration")
        qualifies = duration >= (36 if row["unit"] == "hours" else 2)
        row["score"] = 5 if qualifies and row["ratified"] == "yes" else 0
        training_total += row["score"]
    scores["2.2"] = round(min(training_total, 5), 2)

    guidance_total = 0
    for index, row in enumerate(data["guidance"]):
        row.update({key: _text(form, f"guidance_{key}", index) for key in row})
        if not _row_is_filled(row):
            row["score"] = 0
            continue
        if not row["competition"] or row["category"] not in {"participation", "recognition"}:
            raise ValueError("Complete the competition and category for each student guidance entry.")
        row["score"] = 5
        guidance_total += row["score"]
    scores["2.3"] = round(min(guidance_total, 10), 2)

    fdp_total = 0
    for index, row in enumerate(data["fdp"]):
        row.update({key: _text(form, f"fdp_{key}", index) for key in row})
        if not _row_is_filled(row):
            row["score"] = 0
            continue
        if not row["title"] or not row["organizer"] or not row["days"]:
            raise ValueError("Complete the title, organizer, and duration for each FDP/workshop.")
        if row["mode"] not in {"offline", "online"} or row["external"] not in {"yes", "no"}:
            raise ValueError("Choose the mode and confirm whether each FDP was external to SRIT.")
        days = _number(row["days"], "FDP duration")
        base = 15 if days > 5 else 7.5 if days >= 2 else 0
        row["score"] = base * (0.5 if row["mode"] == "online" else 1) if row["external"] == "yes" else 0
        fdp_total += row["score"]
    scores["2.4"] = round(min(fdp_total, 15), 2)

    mooc_total = 0
    for index, row in enumerate(data["mooc"]):
        row.update({key: _text(form, f"mooc_{key}", index) for key in row})
        # Empty score inputs can be rendered back as "0" after a validation
        # error. Treat rows with no course details and a zero score as blank.
        has_course_details = any(row[key] for key in ("title", "platform", "link"))
        score_is_zero = not row["score"]
        if row["score"]:
            try:
                score_is_zero = float(row["score"]) == 0
            except ValueError:
                score_is_zero = False
        if not has_course_details and score_is_zero:
            row["score"] = 0
            continue
        if not row["title"] or not row["platform"] or not row["score"]:
            raise ValueError("Complete the title, platform, and score for each MOOC.")
        row["score"] = _number(row["score"], "MOOC score", maximum=5)
        mooc_total += row["score"]
    scores["2.5"] = round(min(mooc_total, 5), 2)

    membership_total = 0
    official_role = False
    for index, row in enumerate(data["membership"]):
        row.update({key: _text(form, f"membership_{key}", index) for key in row})
        if not _row_is_filled(row):
            row["score"] = 0
            continue
        if not row["organization"] or row["type"] not in {"national", "international"} or not row["points"]:
            raise ValueError("Complete organization, type, and membership points for each membership.")
        row["score"] = _number(row["points"], "Membership points", maximum=4)
        membership_total += row["score"]
        official_role = official_role or bool(row["position"])
    scores["2.6"] = round(min(membership_total, 4) + (1 if official_role else 0), 2)

    admin_total = 0
    for index, row in enumerate(data["admin"]):
        row.update({key: _text(form, f"admin_{key}", index) for key in row})
        if not _row_is_filled(row):
            row["score"] = 0
            continue
        if not row["activity"] or row["level"] not in {"department", "institution"}:
            raise ValueError("Complete the activity and level for each administrative activity.")
        row["score"] = 5 if row["level"] == "department" else 10
        admin_total += row["score"]
    scores["2.7"] = round(min(admin_total, 25), 2)

    collaboration_total = 0
    award_total = 0
    reviewer_total = 0
    for index, row in enumerate(data["collaboration"]):
        row.update({key: _text(form, f"collaboration_{key}", index) for key in row})
        if not _row_is_filled(row):
            row["score"] = 0
            continue
        if not row["activity"] or row["category"] not in {"resource", "guest_offline", "guest_online", "award", "reviewer"}:
            raise ValueError("Complete the activity and type for each collaborative activity.")
        if row["iqac_approved"] not in {"yes", "no"}:
            raise ValueError("Choose whether IQAC approved each collaborative activity.")
        if row["iqac_approved"] != "yes":
            row["score"] = 0
            continue
        if row["category"] == "resource":
            row["score"] = 10
            collaboration_total += 10
        elif row["category"] == "guest_offline":
            row["score"] = 5
            collaboration_total += 5
        elif row["category"] == "guest_online":
            row["score"] = 2.5
            collaboration_total += 2.5
        elif row["category"] == "award":
            row["score"] = min(5, max(0, 5 - award_total))
            award_total += row["score"]
            collaboration_total += row["score"]
        else:
            row["score"] = min(5, max(0, 5 - reviewer_total))
            reviewer_total += row["score"]
            collaboration_total += row["score"]
    scores["2.8"] = round(min(collaboration_total, 25), 2)

    total_score = round(sum(scores.values()), 2)
    return data, scores, total_score
