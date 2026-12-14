"""Offline workflow, evidence, risk and reporting boundary tests."""
import ast
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.modules.governance.domain import workflow
from backend.modules.risk.domain import review
from backend.modules.reporting.domain import capture_rules
from backend import workflow_builder as w, review_controls as r, reporting_controls as p
from fastapi import HTTPException


def denied(fn, status):
    try:
        fn()
    except HTTPException as error:
        assert error.status_code == status
    else:
        raise AssertionError('Invalid operation accepted')


def main():
    for module in (workflow, review, capture_rules):
        for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                assert all(n.name.split('.')[0] in sys.stdlib_module_names for n in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0 and node.module and node.module.split('.')[0] in sys.stdlib_module_names
    assert w.detail_parent is workflow.detail_parent and w.linked_details is workflow.linked_details
    assert r.group is review.group and p.capture is capture_rules.capture
    rules=w.canonical({'operations.invoice':{'reviewers':['a'],'approvers':['b']}})
    row=dict(workspace_id='w',version=1,base_revision=0,actor_id='a',created=1,rules=json.dumps(rules),reason='Test synthetic')
    events=[dict(target='w:1:'+w.policy_digest(row),actor_id='a')]
    w.verify_history('w',[row],events,0)
    for rows, ev in (([],events),([row],[]),([dict(row,reason='Other synthetic')],events)):
        try:
            w.verify_history('w',rows,ev,0)
        except ValueError:
            pass
        else:
            raise AssertionError('Altered history accepted')
    rule=rules['operations.invoice']
    for allowed in (False,True):
        assert workflow.routing_principal('a','operations.invoice',rule,'reviewers',1,eligible=lambda *_:allowed) == ('a' if allowed else None)
    denied(lambda:w.guard_invoice_details({}, {'line':('operations.invoice_line',{'values':{'invoice_id':'missing'}})}),422)
    denied(lambda:p.config({'metrics':[],'custom':[]}),422)
    denied(lambda:p.validate_reporting({}, {'t':(p.TEMPLATE,{'values':{},'company':'c'})}, 'editor'),403)
    assert p.config({'metrics':['SALES'],'custom':[]}) == {'metrics':['SALES'],'custom':[]}
    assert review.risk_summary({'probability':'0.8','impact_level':'5'})['score']==20
    print('PASS governance boundaries, immutable audit reconciliation and fail-closed routing')

if __name__ == '__main__':
    main()
