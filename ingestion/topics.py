"""Common diseases offered as one-click research topics in the sidebar.

Each label maps to the search phrase sent to PubMed and ClinicalTrials.gov.
On Render every one is ingested at deploy time (ingestion/preload.py), so a
disease added here is on the live site after the next deploy. Every therapy area in the sales
database has at least one disease here, so a loaded topic can also feed the
"research, then sales data" path.
"""

from ingestion.ingest import slugify

DOCUMENTS_PER_SOURCE = 25

DISEASES = {
    "Obesity": "obesity weight loss treatment",                         # Weight Management
    "Type 2 diabetes": "type 2 diabetes treatment",                     # Diabetes Care
    "Heart disease": "heart failure blood pressure cholesterol treatment",  # Heart Health
    "Asthma": "asthma treatment",                                       # Respiratory
    "COPD": "COPD treatment",                                           # Respiratory
    "Breast cancer": "breast cancer treatment",                         # Cancer Care
    "Lung cancer": "lung cancer treatment",                             # Cancer Care
    "Depression": "depression treatment",                               # Mental Health
    "Anxiety": "anxiety disorder treatment",                            # Mental Health
    "Migraine": "migraine treatment",                                   # Pain Relief
    "HIV": "HIV treatment",                                             # Infection Control
    "Influenza": "influenza antiviral treatment",                       # Infection Control
    "Rheumatoid arthritis": "rheumatoid arthritis treatment",           # Bone and Joint
    "Osteoporosis": "osteoporosis treatment",                           # Bone and Joint
    "Psoriasis": "psoriasis treatment",                                 # Skin Care
}

_LABEL_BY_SLUG = {slugify(topic): label for label, topic in DISEASES.items()}


def label_for_slug(slug: str) -> str:
    """Name a saved topic for display: its disease label, or a tidied slug."""
    return _LABEL_BY_SLUG.get(slug) or slug.replace("-", " ").capitalize()
