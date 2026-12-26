"""Shared completion checks and display labels for appraisal pages."""
from datetime import date
from .section_b import SECTION_B_LIMITS, calculate_section_b_score

PROFILE_REQUIRED = ('faculty_name', 'designation', 'department', 'qualification', 'dob', 'joining_date', 'phd_status')
B_FIELDS = tuple(SECTION_B_LIMITS)
STATUS_LABELS = {'DRAFT': 'Draft', 'SUBMITTED': 'Submitted', 'UNDER_REVIEW': 'Under review',
                 'APPROVED': 'Approved', 'CHANGES_REQUESTED': 'Changes requested'}
SECTION_LABELS = {'a': 'Section A · Faculty details', 'qualifications': 'Qualifications',
                  'b': 'Section B · Teaching and learning', 'c': 'Section C · Professional contributions'}


def profile_errors(profile):
    if any(not str(profile.get(k, '') or '').strip() for k in PROFILE_REQUIRED):
        return 'Complete all required faculty details.'
    try:
        dob = date.fromisoformat(profile['dob'])
        joined = date.fromisoformat(profile['joining_date'])
        if dob > joined or joined > date.today():
            return 'Check the date of birth and date of joining.'
    except (ValueError, TypeError):
        return 'Enter valid dates of birth and joining.'
    if profile['phd_status'] not in ('Completed', 'Pursuing', 'Not Yet Registered'):
        return 'Select a valid Ph.D status.'
    return None


def progress(data, extra_sections, status='DRAFT'):
    b = data.get('b') or {}
    try:
        calculate_section_b_score(b)
        b_complete = True
    except ValueError:
        # Previously submitted appraisals retain their historical status.
        b_complete = status in ('SUBMITTED', 'UNDER_REVIEW', 'APPROVED') and all(key in b for key in B_FIELDS)
    done = {
        'a': not profile_errors(data.get('a') or {}),
        'qualifications': bool(data.get('qualifications')) and all(
            row.get('qualification_level') and row.get('specialization') for row in data.get('qualifications', [])),
        'b': b_complete,
        'c': bool((data.get('c') or {}).get('reviewed',
                  bool(data.get('c')) and status in ('SUBMITTED', 'UNDER_REVIEW', 'APPROVED'))),
    }
    done.update({key: bool(data.get(key)) for key in extra_sections})
    return done
