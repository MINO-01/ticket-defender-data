"""V2 rank-only research overlay. No truth/role/case data accepted."""
from collections import defaultdict
from datetime import datetime
import json, math
from services.exp4_review import require

VERSION = 'exp4-v2-verified-excess-rank'
MAX_ROWS = 400_000

def policy_limit(m):
    ok = (m.get('ledgerCompleteSnapshot') is True
          and m.get('quantityDataStatus') == 'COMPLETE'
          and m.get('cancellationHandling') == 'NETTED'
          and m.get('duplicateHandling') == 'DEDUPLICATED'
          and m.get('duplicateSourceRowsRejected') is True
          and bool(m.get('sourceVersion')) and bool(m.get('sourceAsOf'))
          and m.get('policyVerificationStatus') == 'CONFIRMED')
    limit=m.get('confirmedPurchaseLimit')
    return limit if ok and type(limit) is int and limit>0 else None

def aware(s):
    dt=datetime.fromisoformat(s.replace('Z','+00:00'))
    require(dt.utcoffset() is not None,'quantity timestamp not offset aware')
    return dt

def validated_scope(m, scope, rows, active_counts):
    """Return verified quantities or None if policy/quantity is ineligible.
    A claimed complete scope with inconsistent data is a hard integrity failure."""
    limit=policy_limit(m)
    if limit is None:return None
    require(all(m[k]==scope[k] for k in ('eventId','performanceId','ledgerVersionId')),
            'quantity scope identity mismatch')
    expected={'expectedAccountCount':len(rows)}
    totals={'expectedActiveSourceRowCount':'active_source_row_count',
            'expectedTicketUnitRowCount':'ticket_unit_row_count',
            'expectedOrderLineRowCount':'order_line_row_count',
            'expectedOrderLineTicketQuantity':'order_line_ticket_quantity',
            'expectedActualTicketQuantity':'actual_ticket_quantity'}
    expected.update({key:sum(r[col] for r in rows) for key,col in totals.items()})
    require(all(m.get(k)==v for k,v in expected.items()),'quantity manifest totals mismatch')
    accounts={}
    for r in rows:
        a=r['account_hmac']; q=r['actual_ticket_quantity']
        require(a not in accounts and type(q) is int and q>0,'invalid quantity row')
        require(r['active_source_row_count']>0 and
                r['active_source_row_count']==r['ticket_unit_row_count']+r['order_line_row_count'] and
                q==r['ticket_unit_row_count']+r['order_line_ticket_quantity'],
                'quantity row arithmetic mismatch')
        require(r['source_version']==m['sourceVersion'] and aware(r['source_as_of'])==aware(m['sourceAsOf']),
                'quantity source version mismatch')
        require(active_counts.get(a)==r['active_source_row_count'],'active row count mismatch')
        accounts[a]=q
    require(set(accounts)==set(active_counts),'active account coverage mismatch')
    return {'limit':limit,'quantities':accounts,'performance':(scope['eventId'],scope['performanceId'])}

def load_quantity_evidence(db, job_id):
    """Read evidence from the caller's single read-only snapshot."""
    scope_map={}
    for r in db.execute('SELECT * FROM mei_artifact_scopes WHERE job_id=?',(job_id,)):
        scope_map[r['scope_id']]={'eventId':r['event_id'],'performanceId':r['performance_id'],'ledgerVersionId':r['ledger_version_id']}
    manifests={r['scope_id']:json.loads(r['manifest_json']) for r in db.execute('SELECT * FROM mei_artifact_exp3_quantity_scopes WHERE job_id=?',(job_id,))}
    require(set(manifests)<=set(scope_map),'unknown quantity scope')
    active=defaultdict(dict); rows=defaultdict(list); n=0
    for r in db.execute('SELECT scope_id,account_id,count(*) n FROM mei_artifact_rows WHERE job_id=? GROUP BY scope_id,account_id',(job_id,)):
        active[r['scope_id']][r['account_id']]=r['n']
    for r in db.execute('SELECT * FROM mei_artifact_exp3_account_quantities WHERE job_id=? ORDER BY scope_id,account_hmac',(job_id,)):
        n+=1; require(n<=MAX_ROWS,'quantity row budget')
        rows[r['scope_id']].append(dict(r))
    require(set(active)<=set(scope_map) and set(rows)<=set(manifests),'unknown active/quantity scope')
    evidence={sid:validated_scope(manifests[sid],scope,rows[sid],active[sid]) if sid in manifests else None for sid,scope in scope_map.items()}
    candidate_scopes=defaultdict(set)
    for r in db.execute('SELECT candidate_id,scope_id FROM mei_artifact_candidate_scopes WHERE job_id=?',(job_id,)):
        require(r['scope_id'] in scope_map,'unknown candidate scope')
        candidate_scopes[r['candidate_id']].add(r['scope_id'])
    return dict(candidate_scopes),evidence

def rerank(units,candidate_scopes,evidence):
    out=[]
    for u in units:
        members=set(u['accounts']); require(len(members)==len(u['accounts']) and len(members)>=2,'bad review members')
        base=u['score']; require(type(base) in (float,int) and math.isfinite(base) and 0<=base<=1,'bad source score')
        ids=u['sourceCandidateIds'];require(ids and all(cid in candidate_scopes and candidate_scopes[cid] for cid in ids),'candidate scope missing')
        scopes=set().union(*(candidate_scopes[cid] for cid in ids))
        require(scopes<=set(evidence),'unknown source scope')
        observed=defaultdict(set); excess=defaultdict(set); pairs=0; excess_pairs=0
        eligible=0
        for sid in sorted(scopes):
            e=evidence[sid]
            if e is None:continue
            eligible+=1; p=e['performance']
            for a in sorted(members & e['quantities'].keys()):
                q=e['quantities'][a];observed[a].add(p);pairs+=1
                if q>e['limit']:
                    excess[a].add(p);excess_pairs+=1
        E=len(excess)/len(members)
        status=('UNAVAILABLE' if not eligible or not observed else
                'COMPLETE_SOURCE_SCOPE_EVIDENCE' if eligible==len(scopes) and len(observed)==len(members) else
                'PARTIAL_OBSERVED_LOWER_BOUND')
        new=dict(u)
        new.update(score=round((base+E)/2,4),v1Score=base,
                   scoreMeaning='RESEARCH_RANK_MEAN_V1_MAX_SCORE_AND_VERIFIED_EXCESS_ACCOUNT_FRACTION',
                   scoreVersion=VERSION,priorityBandMeaning='INHERITED_V1_SOURCE_BAND_NOT_V2_BAND',
                   scoreBreakdownV2=dict(sourceScore=base,verifiedExcessAccountFraction=E,
                        memberCount=len(members),accountsWithVerifiedQuantity=len(observed),
                        accountsWithVerifiedExcess=len(excess),
                        accountsWithRepeatedVerifiedExcess=sum(len(v)>=2 for v in excess.values()),
                        verifiedActiveAccountScopePairs=pairs,verifiedExcessAccountScopePairs=excess_pairs,
                        sourceScopeCount=len(scopes),verifiedScopeCount=eligible,
                        quantityEvidenceStatus=status))
        out.append(new)
    return sorted(out,key=lambda u:(-u['score'],-u['v1Score'],u['candidateId']))
