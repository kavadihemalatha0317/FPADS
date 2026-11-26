
# FPADS - Section B: Teaching & Learning
# Flask + Oracle compatible calculation logic

MAX_SECTION_B = 150

COMPONENTS = [
    "teaching_process",
    "student_feedback",
    "results",
    "theory_files",
    "practical_files"
]


def calculate_section_b_score(scores):
    total = 0

    for component in COMPONENTS:
        try:
            score = float(scores.get(component, 0))
        except (ValueError, TypeError):
            raise ValueError(f"Invalid score for {component}")

        if score < 0:
            raise ValueError(f"{component} cannot be negative")

        total += score

    final_score = min(total, MAX_SECTION_B)

    return {
        "teaching_process": float(scores.get("teaching_process", 0)),
        "student_feedback": float(scores.get("student_feedback", 0)),
        "results": float(scores.get("results", 0)),
        "theory_files": float(scores.get("theory_files", 0)),
        "practical_files": float(scores.get("practical_files", 0)),
        "raw_total": total,
        "final_score": final_score,
        "maximum_score": MAX_SECTION_B
    }
