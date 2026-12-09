import unittest, copy
from services.exp4_rank_v2 import policy_limit, validated_scope, rerank
def manifest():
    return dict(ledgerCompleteSnapshot=True,quantityDataStatus='COMPLETE',cancellationHandling='NETTED',duplicateHandling='DEDUPLICATED',duplicateSourceRowsRejected=True,sourceVersion='v',sourceAsOf='2026-11-15T00:00:00Z',policyVerificationStatus='CONFIRMED',confirmedPurchaseLimit=4,eventId='e',performanceId='p',ledgerVersionId='l',expectedAccountCount=1,expectedActiveSourceRowCount=1,expectedTicketUnitRowCount=0,expectedOrderLineRowCount=1,expectedOrderLineTicketQuantity=5,expectedActualTicketQuantity=5)
def row():
    return dict(account_hmac='a',active_source_row_count=1,ticket_unit_row_count=0,order_line_row_count=1,order_line_ticket_quantity=5,actual_ticket_quantity=5,source_version='v',source_as_of='2026-11-15T00:00:00+00:00')
def unit(i='u',members=('a','b'),score=.6,ids=('c',)):
    return dict(candidateId=i,accounts=list(members),score=score,sourceCandidateIds=list(ids),priorityBand='HIGH')
def scope(q,p='p',limit=4):
    return dict(limit=limit,quantities=q,performance=('e',p))
class TestV2(unittest.TestCase):
    def test_verified_limit(self):
        self.assertEqual(policy_limit(manifest()),4)
    def test_unconfirmed_and_invalid_limit(self):
        for changes in ({'policyVerificationStatus':'UNKNOWN'},{'confirmedPurchaseLimit':0},{'confirmedPurchaseLimit':True},{'ledgerCompleteSnapshot':False},{'cancellationHandling':'UNKNOWN'},{'duplicateSourceRowsRejected':False}):
            self.assertIsNone(policy_limit(dict(manifest(),**changes)))
    def test_verified_scope(self):
        m=manifest();s={k:m[k] for k in ('eventId','performanceId','ledgerVersionId')}
        self.assertEqual(validated_scope(m,s,[row()],{'a':1})['quantities'],{'a':5})
    def test_manifest_mismatch(self):
        m=manifest();s={k:m[k] for k in ('eventId','performanceId','ledgerVersionId')};m['expectedActualTicketQuantity']=6
        with self.assertRaises(RuntimeError):validated_scope(m,s,[row()],{'a':1})
    def test_missing_active_member(self):
        m=manifest();s={k:m[k] for k in ('eventId','performanceId','ledgerVersionId')}
        with self.assertRaises(RuntimeError):validated_scope(m,s,[row()],{'a':1,'b':1})
    def test_source_scope_mismatch(self):
        m=manifest();s={k:m[k] for k in ('eventId','performanceId','ledgerVersionId')};s['eventId']='other'
        with self.assertRaises(RuntimeError):validated_scope(m,s,[row()],{'a':1})
    def test_arithmetic_mismatch(self):
        m=manifest();s={k:m[k] for k in ('eventId','performanceId','ledgerVersionId')};r=row();r['order_line_ticket_quantity']=4;m['expectedOrderLineTicketQuantity']=4
        with self.assertRaises(RuntimeError):validated_scope(m,s,[r],{'a':1})
    def test_at_limit_not_excess(self):
        r=rerank([unit()],{'c':{0}},{0:scope({'a':4,'b':3})})[0]
        self.assertEqual(r['score'],.3);self.assertEqual(r['scoreBreakdownV2']['verifiedExcessAccountFraction'],0)
    def test_excess_and_repeat_count_once(self):
        r=rerank([unit()],{'c':{0,1}},{0:scope({'a':5,'b':4}),1:scope({'a':6,'b':4},'p2')})[0]
        self.assertEqual(r['score'],.55);self.assertEqual(r['scoreBreakdownV2']['accountsWithRepeatedVerifiedExcess'],1)
        self.assertEqual(r['scoreBreakdownV2']['accountsWithVerifiedExcess'],1)
    def test_same_performance_not_repeat(self):
        r=rerank([unit()],{'c':{0,1}},{0:scope({'a':5,'b':4}),1:scope({'a':6,'b':4})})[0]
        self.assertEqual(r['scoreBreakdownV2']['accountsWithRepeatedVerifiedExcess'],0)
    def test_exclude_unrelated_scope(self):
        r=rerank([unit()],{'c':{0}},{0:scope({'a':4,'b':4}),1:scope({'a':9,'b':9})})[0]
        self.assertEqual(r['scoreBreakdownV2']['accountsWithVerifiedExcess'],0)
    def test_partial_and_unavailable(self):
        a=rerank([unit()],{'c':{0,1}},{0:scope({'a':5}),1:None})[0]
        self.assertEqual(a['scoreBreakdownV2']['quantityEvidenceStatus'],'PARTIAL_OBSERVED_LOWER_BOUND')
        self.assertEqual(a['scoreBreakdownV2']['verifiedExcessAccountFraction'],.5)
        b=rerank([unit()],{'c':{0}},{0:None})[0]
        self.assertEqual(b['scoreBreakdownV2']['quantityEvidenceStatus'],'UNAVAILABLE');self.assertEqual(b['score'],.3)
    def test_scope_union_and_no_mutation(self):
        u=unit(ids=('c','d'));before=copy.deepcopy(u)
        r=rerank([u],{'c':{0},'d':{1}},{0:scope({'a':5,'b':4}),1:scope({'a':4,'b':5},'p2')})[0]
        self.assertEqual(r['score'],.8);self.assertEqual(u,before);self.assertEqual(r['accounts'],u['accounts']);self.assertEqual(r['sourceCandidateIds'],u['sourceCandidateIds'])
    def test_rank_tie_and_order(self):
        a=unit('a',score=.5,ids=('c',));b=unit('b',score=.5,ids=('d',))
        e={0:scope({'a':5,'b':4})};m={'c':{0},'d':{0}}
        self.assertEqual(rerank([b,a],m,e),rerank([a,b],m,e))
        self.assertEqual(rerank([b,a],m,e)[0]['candidateId'],'a')
    def test_missing_candidate_scope(self):
        with self.assertRaises(RuntimeError):rerank([unit()],{}, {})
if __name__=='__main__':unittest.main()
