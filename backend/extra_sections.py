"""Register future sections when the college supplies the rubric.

Each entry maps a URL-safe key (for example "d") to a dict with a display
label, a Jinja template path, and a calculate(form) function returning
JSON-serializable validated data. Templates must post version and site_csrf.
"""
EXTRA_SECTIONS = {}
