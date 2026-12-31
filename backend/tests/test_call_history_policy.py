import unittest
try:
    from app.services.call_history_policy import outcome
except ModuleNotFoundError:
    from call_history_policy import outcome
class HistoryPolicyTest(unittest.TestCase):
    def test_missed(self): self.assertEqual(outcome('EXPIRED','MISSED',False,False),'MISSED')
    def test_cancelled(self): self.assertEqual(outcome('CANCELLED','MISSED',False,False),'CANCELLED')
    def test_elsewhere(self): self.assertEqual(outcome('ENDED','ALREADY_CONNECTED',False,False),'ANSWERED_ELSEWHERE')
    def test_rejected(self): self.assertEqual(outcome('FAILED','REJECTED',False,False),'REJECTED')
    def test_unconnected(self): self.assertEqual(outcome('ENDED','DISCONNECTED',True,False),'ENDED_UNVERIFIED')
    def test_connected(self): self.assertEqual(outcome('ENDED','DISCONNECTED',False,True),'COMPLETED')
    def test_outgoing(self): self.assertEqual(outcome('EXPIRED','DISCONNECTED',True,False),'UNANSWERED')
    def test_offline(self): self.assertEqual(outcome('ALL_CONTACTS_UNREACHABLE','MISSED',False,False),'MISSED')
    def test_failed(self): self.assertEqual(outcome('FAILED','DISCONNECTED',False,False),'FAILED')
