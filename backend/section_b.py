"""Section B scores and their individual maximums."""
from decimal import Decimal, InvalidOperation

# Update these values when the college confirms its official rubric.
SECTION_B_LIMITS = {
    'teaching_process': 60,
    'student_feedback': 30,
    'results': 20,
    'theory_files': 20,
    'practical_files': 20,
}
SECTION_B_LABELS = {
    'teaching_process': 'Teaching Process Score',
    'student_feedback': 'Student Feedback Score',
    'results': 'Results Score',
    'theory_files': 'Theory Course Files Score',
    'practical_files': 'Practical Course Files Score',
}
MAX_SECTION_B = sum(SECTION_B_LIMITS.values())
COMPONENTS = tuple(SECTION_B_LIMITS)


def calculate_section_b_score(scores):
    values = {}
    for component, maximum in SECTION_B_LIMITS.items():
        label = SECTION_B_LABELS[component]
        raw = str(scores.get(component, '')).strip()
        try:
            if not raw or len(raw) > 32:
                raise InvalidOperation
            value = Decimal(raw)
            if not value.is_finite() or not 0 <= value <= maximum:
                raise InvalidOperation
            if value.as_tuple().exponent < -2:
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            raise ValueError(f'{label} must be between 0 and {maximum}, with up to 2 decimal places.') from None
        values[component] = value

    total = float(sum(values.values(), Decimal(0)))
    return {
        **{component: float(value) for component, value in values.items()},
        'raw_total': total,
        'final_score': total,
        'maximum_score': MAX_SECTION_B,
    }
