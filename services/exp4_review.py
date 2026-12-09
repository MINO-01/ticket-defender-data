"""Pinned exp4 grouping; calculation copied from the verified research package."""
from collections import defaultdict
from itertools import combinations
import hashlib,json

VERSION='exp4-minimal-review-v1'
STRONG=frozenset({'refund_account_hash','phone_hash','device_id_hash','address_hash'})
MAX_PAIRS=2_000_000

def require(ok,msg):
    if not ok: raise RuntimeError(msg)

def compatible(a,b,witness):
    x,y=set(a['accounts']),set(b['accounts']); common=x&y
    return (len(common)>=2 and (x<=y or y<=x or 2*len(common)>=len(x|y))
            and bool(witness[a['candidateId']] & witness[b['candidateId']]))

def review_units(raw,witness):
    require(len(raw)<=10000,'candidate budget')
    require(len({r['candidateId'] for r in raw})==len(raw),'duplicate candidate ID')
    raw=sorted(raw,key=lambda r:(-r['score'],r['candidateId']))
    groups=[]; comparisons=0
    for candidate in raw:
        for group in groups:
            ok=True
            for prev in group:
                comparisons+=1;require(comparisons<=MAX_PAIRS,'review comparison budget exceeded')
                if not compatible(candidate,prev,witness):ok=False;break
            if ok:group.append(candidate);break
        else:groups.append([candidate])
    result=[]
    for group in groups:
        representative=group[0];ids=[r['candidateId'] for r in group]
        members=sorted(set().union(*(set(r['accounts']) for r in group)))
        result.append(dict(candidateId='review-'+hashlib.sha256(json.dumps(sorted(ids),separators=(',',':')).encode()).hexdigest(),accounts=members,score=representative['score'],priorityBand=representative['priorityBand'],representativeCandidateId=representative['candidateId'],sourceCandidateIds=ids,sourceScores=[{'candidateId':r['candidateId'],'score':r['score']} for r in group],kind='COMPOSITE_REVIEW_SCOPE' if len(group)>1 else 'SINGLE_CANDIDATE_REVIEW_SCOPE',scoreMeaning='MAX_ORIGINAL_CANDIDATE_SCORE_NOT_UNION_SCORE'))
    require(sorted(i for r in result for i in r['sourceCandidateIds'])==sorted(r['candidateId'] for r in raw),'source loss')
    require(set().union(*(set(r['accounts']) for r in result))==set().union(*(set(r['accounts']) for r in raw)),'account loss')
    return result

def load_review_input(db,job_id):
    job=db.execute('SELECT * FROM mei_artifact_jobs WHERE job_id=?',(job_id,)).fetchone()
    raw=[];scopes={};members=defaultdict(list)
    for r in db.execute('SELECT candidate_id,account_id FROM mei_artifact_candidate_members WHERE job_id=? ORDER BY candidate_id,account_id',(job_id,)):members[r['candidate_id']].append(r['account_id'])
    for r in db.execute('SELECT candidate_id,scope_id FROM mei_artifact_candidate_scopes WHERE job_id=?',(job_id,)):scopes.setdefault(r['candidate_id'],set()).add(r['scope_id'])
    for r in db.execute('SELECT * FROM mei_artifact_candidates WHERE job_id=? ORDER BY score DESC,candidate_id',(job_id,)):
        cid=r['candidate_id'];summary=json.loads(r['summary_json']);require(len(members[cid])==r['distinct_account_count'] and summary['scoreBreakdown']['score']==r['score'],'candidate mismatch')
        raw.append(dict(candidateId=cid,score=r['score'],accounts=members[cid],priorityBand=r['priority_band'],summary=summary))
    require(len(raw)==job['candidate_count'],'candidate count mismatch')
    # Eligible evidence groups are built by the pinned engine after hub checks and actual GDS membership.
    # Token and witness data remain in memory; never exported.
    obs=defaultdict(lambda:defaultdict(set)); group_members=defaultdict(list); operations=0
    for r in db.execute('SELECT group_id,account_id FROM mei_artifact_evidence_members WHERE job_id=? ORDER BY group_id,account_id',(job_id,)):group_members[r['group_id']].append(r['account_id'])
    for r in db.execute('SELECT g.*,s.performance_id FROM mei_artifact_evidence_groups g JOIN mei_artifact_scopes s ON s.job_id=g.job_id AND s.scope_id=g.scope_id WHERE g.job_id=?',(job_id,)):
        if r['signal'] not in STRONG:continue
        for a,b in combinations(group_members[r['group_id']],2):
            operations+=1;require(operations<=MAX_PAIRS,'evidence pair budget exceeded')
            obs[(a,b)][(r['signal'],r['token'])].add((r['scope_id'],r['performance_id']))
    witness={}
    for candidate in raw:
        cid=candidate['candidateId'];keys=set()
        for a,b in combinations(candidate['accounts'],2):
            operations+=1;require(operations<=MAX_PAIRS,'evidence pair budget exceeded')
            for (signal,token),seen in obs.get((a,b),{}).items():
                if len({perf for scope,perf in seen if scope in scopes.get(cid,set())})>=2:keys.add((signal,token,a,b))
        witness[cid]=keys
    return raw,witness
