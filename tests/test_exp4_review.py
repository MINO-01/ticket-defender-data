import unittest,copy
from services.exp4_review import review_units,compatible,MAX_PAIRS

def c(i,accounts,score):return dict(candidateId=i,accounts=sorted(accounts),score=score,priorityBand='HIGH')
def w(a,b,token='x'):return ('phone_hash',token,a,b)
class Tests(unittest.TestCase):
    def test_subset(self):
        a,b=c('a','abc',.8),c('b','abcd',.7);r=review_units([a,b],{'a':{w('a','b')},'b':{w('a','b')}});self.assertEqual(len(r),1);self.assertEqual(r[0]['accounts'],list('abcd'));self.assertEqual(r[0]['score'],.8)
    def test_partial_overlap(self):
        a,b=c('a','abcd',.8),c('b','abce',.7);self.assertEqual(len(review_units([a,b],{'a':{w('a','b')},'b':{w('a','b')}})),1)
    def test_no_witness(self):
        a,b=c('a','abcd',.8),c('b','abc',.7);self.assertEqual(len(review_units([a,b],{'a':set(),'b':set()})),2)
    def test_different_token(self):
        a,b=c('a','abc',.8),c('b','abcd',.7);self.assertEqual(len(review_units([a,b],{'a':{w('a','b')},'b':{w('a','b','y')}})),2)
    def test_single_bridge(self):
        a,b=c('a','abc',.8),c('b','cde',.7);self.assertEqual(len(review_units([a,b],{'a':set(),'b':set()})),2)
    def test_no_transitive_merge(self):
        a,b,d=c('a','abcd',.9),c('b','bcde',.8),c('c','cdef',.7);ws={'a':{w('b','c')},'b':{w('b','c'),w('d','e')},'c':{w('d','e')}};r=review_units([a,b,d],ws);self.assertEqual([x['sourceCandidateIds'] for x in r],[['a','b'],['c']])
    def test_jaccard_floor(self):
        a,b=c('a','abcdef',.9),c('b','abghij',.8);self.assertEqual(len(review_units([a,b],{'a':{w('a','b')},'b':{w('a','b')}})),2)
    def test_determinism_and_no_mutation(self):
        a,b=c('a','abc',.8),c('b','abcd',.8);raw=[b,a];old=copy.deepcopy(raw);ws={'a':{w('a','b')},'b':{w('a','b')}};self.assertEqual(review_units(raw,ws),review_units(raw[::-1],ws));self.assertEqual(raw,old);self.assertEqual(review_units(raw,ws)[0]['representativeCandidateId'],'a')
    def test_empty(self):self.assertEqual(review_units([],{}),[])
    def test_duplicate_id_fails(self):
        with self.assertRaises(RuntimeError):review_units([c('a','ab',.8),c('a','ac',.7)],{'a':set()})
    def test_all_sources_preserved(self):
        raw=[c('a','abc',.8),c('b','abcd',.7),c('c','xy',.6)];out=review_units(raw,{'a':{w('a','b')},'b':{w('a','b')},'c':set()});self.assertEqual({i for r in out for i in r['sourceCandidateIds']},{'a','b','c'});self.assertEqual(set().union(*(set(r['accounts']) for r in out)),set('abcdxy'))
if __name__=='__main__':unittest.main()
