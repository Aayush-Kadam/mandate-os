import unittest
import tempfile
from support import approved_simulator
from decimal import Decimal as D
from mandate_os.core import State, Order, Simulator, evaluate


class FinancialTests(unittest.TestCase):
    def simulator(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return approved_simulator(directory.name)

    def test_initial_nav(self):
        self.assertEqual(State().nav, D('1000000'))

    def test_blocked_unchanged(self):
        sim = self.simulator(); before = sim.state
        result = sim.submit(Order('BUY', 250))
        self.assertEqual(result['reason'], 'RISK_ISSUER_CONCENTRATION')
        self.assertIs(sim.state, before)

    def test_permitted(self):
        sim = self.simulator()
        self.assertEqual(sim.submit(Order('BUY', 80))['verdict'], 'ALLOW')
        self.assertEqual(sim.state.cash, D('92000'))
        self.assertEqual(sim.state.company_a, 480)
        self.assertEqual(sim.state.nav, D('1000000'))

    def test_boundary(self):
        self.assertEqual(evaluate(State(), Order('BUY', 100))[0], 'ALLOW')
        self.assertEqual(evaluate(State(), Order('BUY', 101))[0], 'DENY')

    def test_invalid_schema(self):
        for q in [-1, 0, True, 1.5, '80']:
            self.assertEqual(evaluate(State(), Order('BUY', q))[0], 'DENY')

    def test_unsupported_scope(self):
        for o in [Order('BUY',80,currency='EUR'),Order('BUY',80,venue='LIVE'),Order('BUY',80,instrument='OTHER')]:
            self.assertEqual(evaluate(State(),o)[0],'DENY')

    def test_sale(self):
        self.assertEqual(evaluate(State(), Order('SELL', 80))[2].cash,D('108000'))

    def test_short(self):
        self.assertEqual(evaluate(State(company_a=1),Order('SELL',2))[1],'SHORT_SALE')

    def test_cash(self):
        self.assertEqual(evaluate(State(cash=D('50000')),Order('BUY',1))[1],'MINIMUM_CASH')

    def test_order_limit(self):
        self.assertEqual(evaluate(State(),Order('BUY',351))[1],'ORDER_LIMIT')

    def test_bounded_reference(self):
        # Independent integer-cents oracle for the frozen $1m fixture.
        for q in range(1,401):
            expected = q <= 100
            verdict, _, post = evaluate(State(),Order('BUY',q))
            self.assertEqual(verdict=='ALLOW',expected)
            if expected:
                self.assertEqual(post.cash,D(100000-q*100))


if __name__ == '__main__': unittest.main()
