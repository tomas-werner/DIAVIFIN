"""Candidate 20-table metadata, isolated from the operational pilot."""
from sqlalchemy import MetaData
from . import collaboration as c, group_budget_history as h

def candidate_metadata():
    from . import document_vault, financial_server
    if len(c.meta.tables)!=19:raise ValueError('Unexpected legacy contract')
    m=MetaData()
    for t in c.meta.sorted_tables:t.to_metadata(m)
    h.register(m)
    return m

def expected_count(metadata):
    # Only the canonical 19-table contract or its exact isolated extension.
    names=set(c.meta.tables)
    if len(names)!=19:raise ValueError('Unexpected canonical schema')
    if set(metadata.tables)==names:return 19
    if set(metadata.tables)==names|{h.TABLE}:return 20
    raise ValueError('Unexpected candidate schema')
