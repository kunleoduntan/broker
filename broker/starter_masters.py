"""Starter masters for a new broker: the classes of business, and a Broker Settings record with the recommended policies.

Added once, when the app is first installed (or first migrated after this release), and never again, so a class the company deletes
or edits does not come back. Anything that already exists is left exactly as it is. Seeding is best effort: a failure is logged and
never stops an install."""
from __future__ import annotations

import logging

from velora import get_list, new_doc
from velora.settings import get_setting, set_setting

log = logging.getLogger(__name__)
KEY = "broker.starter_masters.done"

# code, name, business type, tail. The codes are the ones the Nigeria rule pack's commission caps already use.
CLASSES = [
    ("motor", "Motor", "General", "Short"), ("fire", "Fire and Special Perils", "General", "Short"),
    ("marine_cargo", "Marine Cargo", "General", "Short"), ("marine_hull", "Marine Hull", "General", "Short"),
    ("aviation", "Aviation", "General", "Short"), ("engineering", "Engineering", "General", "Short"),
    ("bonds", "Bonds and Guarantees", "General", "Short"), ("personal_accident", "Personal Accident", "General", "Short"),
    ("liability", "General and Public Liability", "General", "Long"), ("professional_indemnity", "Professional Indemnity", "General", "Long"),
    ("oil_gas", "Oil and Gas (Energy)", "General", "Long"), ("agriculture", "Agricultural", "General", "Short"),
    ("workmen_comp", "Workmen's Compensation", "General", "Short"), ("miscellaneous", "Miscellaneous Accident", "General", "Short"),
    ("group_life", "Group Life", "Life", "Short"), ("individual_life", "Individual Life", "Life", "Long"),
    ("annuity", "Annuity", "Life", "Long"), ("health", "Health", "Health", "Short"),
    ("reinsurance_treaty", "Reinsurance - Treaty", "Reinsurance", "Long"), ("reinsurance_fac", "Reinsurance - Facultative", "Reinsurance", "Short"),
]


def seed_masters(force: bool = False) -> dict:
    """Add the starter masters. Returns what was added; does nothing if it already ran, unless ``force``."""
    if not force and get_setting(KEY, False):
        return {"classes": 0, "settings": 0, "skipped": True}
    added = {"classes": 0, "settings": 0, "skipped": False}
    have = {r["class_code"] for r in get_list("Insurance Class", fields=["class_code"], limit=10000, ignore_permissions=True)}
    for code, name, kind, tail in CLASSES:
        if code in have:
            continue
        try:
            new_doc("Insurance Class", class_code=code, class_name=name, business_type=kind, tail=tail).insert(ignore_permissions=True)
            added["classes"] += 1
        except Exception as ex:                                    # one bad starter record must not stop the rest
            log.warning("Broker starter class %s skipped: %s", code, ex)
    try:
        if not get_list("Broker Settings", fields=["name"], limit=1, ignore_permissions=True):
            new_doc("Broker Settings", settings_name="Default").insert(ignore_permissions=True)
            added["settings"] = 1
    except Exception as ex:
        log.warning("Broker starter settings skipped: %s", ex)
    set_setting(KEY, True)
    return added
