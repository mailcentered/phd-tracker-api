from app.models.models import SOURCE_SCOPE_GLOBAL, Source, db

GLOBAL_SOURCES = [
    {"name": "FindAPhD", "base_url": "https://www.findaphd.com", "adapter": "undetected-chromedriver", "note": "Primary aggregator"},
    {"name": "ScholarshipDB", "base_url": "https://www.scholarshipdb.net", "adapter": "undetected-chromedriver", "note": ""},
    {"name": "jobs.ac.uk", "base_url": "https://www.jobs.ac.uk", "adapter": "rss", "note": "RSS feed per discipline"},
    {"name": "OpportunityDesk", "base_url": "https://opportunitydesk.org", "adapter": "rss", "note": ""},
    {"name": "Indeed", "base_url": "https://www.indeed.com", "adapter": "rss", "note": "Noisy, mostly non-academic", "enabled": False},
    {"name": "PhDPortal", "base_url": "https://www.phdportal.com", "adapter": "requests+bs4", "note": ""},
    {"name": "UniversityPositions.eu", "base_url": "https://www.universitypositions.eu", "adapter": "requests+bs4", "note": ""},
    {"name": "LinkedIn", "base_url": "https://www.linkedin.com/jobs", "adapter": "playwright", "note": "Login session required", "commercial_safe": False},
    {"name": "Glassdoor", "base_url": "https://www.glassdoor.com", "adapter": "playwright", "note": "Heavy bot detection", "enabled": False, "commercial_safe": False},
    {"name": "WhatsApp groups", "base_url": "local://clipboard", "adapter": "clipboard+vision", "note": "Manual paste, Claude Vision parse"},
]


def seed_global_sources():
    """Insert global sources if none exist yet. Idempotent."""
    if Source.query.filter_by(scope=SOURCE_SCOPE_GLOBAL).count() > 0:
        return 0

    count = 0
    for src in GLOBAL_SOURCES:
        s = Source(
            name=src["name"],
            base_url=src["base_url"],
            adapter=src["adapter"],
            enabled=src.get("enabled", True),
            note=src.get("note", ""),
            scope=SOURCE_SCOPE_GLOBAL,
            user_id=None,
            commercial_safe=src.get("commercial_safe", True),
        )
        db.session.add(s)
        count += 1

    db.session.commit()
    return count
