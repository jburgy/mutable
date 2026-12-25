
from unittest import TestCase, main

from mutable import mutates, scope


class MutableTest(TestCase):

    def setUp(self):
        @mutates
        def fib(n):
            return n if n<2 else fib(n-1)+fib(n-2)
        self.fib = fib

    def tearDown(self):
        del self.fib

    def test_update(self):
        fib  = self.fib
        fib5 = fib.ref(5)  # type: ignore[attr-defined]
        fib7 = fib.ref(7)  # type: ignore[attr-defined]
        self.assertIsNone(fib5())
        self.assertIsNone(fib7())
        self.assertEqual(fib(7), 13)
        self.assertEqual(fib(5), 5)
        self.assertIsNotNone(fib5())
        self.assertIsNotNone(fib7())
        self.assertIn(fib7(), fib5().callers)
        with scope:
            self.assertEqual(fib(5), 5)
            self.assertEqual(fib(7), 13)
            fib5.value = 3
            with self.assertRaises(AttributeError):
                _ = fib5.value
            self.assertIsNotNone(fib5())
            self.assertIsNotNone(fib7())  # created by shadowing
            self.assertEqual(set(), fib5().callers)  # new entry never called
            self.assertEqual(fib(5), 3)  # overridden
            self.assertEqual(fib(7), 9)
            self.assertIn(fib7(), fib5().callers)
        self.assertIn(fib7(), fib5().callers)
        
    def test_edges(self):
        fib = self.fib
        @mutates
        def f(n):
            return -n
        @mutates
        def g(n):
            return f(fib(n))
        
        f3 = f.ref(3)  # type: ignore[attr-defined]
        f5 = f.ref(5)  # type: ignore[attr-defined]
        g5 = g.ref(5)  # type: ignore[attr-defined]
        fib5 = fib.ref(5)  # type: ignore[attr-defined]
        self.assertIsNone(f5())
        self.assertEqual(g(5), -5)
        self.assertIn(g5(), f5().callers)
        self.assertIn(g5(), fib5().callers)
        with scope:
            fib5.value = 3
            with self.assertRaises(AttributeError):
                _ = fib5.value
            self.assertNotIn(g5(), f5().callers)
            self.assertNotIn(g5(), fib5().callers)
            self.assertEqual(fib(5), 3)
            self.assertEqual(g(5), -3)
            self.assertIn(g5(), f3().callers)  # predicate caller
            self.assertIn(g5(), fib5().callers)
        self.assertIsNone(f3())
        with self.assertRaises(AttributeError):
            _ = f3().callers
    
    def test_garbage(self):
        from gc import collect, garbage
    
        @mutates
        def collatz(m, n):
            return n if m==1 else collatz(3*m+1 if m&1 else m//2, n+1)  # noqa F821
           
        self.assertEqual(collatz(17, 0), 12)
        self.assertIn(collatz.ref(17, 0)(), collatz.ref(52, 1)().callers)  # type: ignore[attr-defined]
        del collatz
        collect()
        self.assertEqual([], garbage)
        
    def _test_indirection(self, f, g, h, collatz, g27_value=None):
        c27 = collatz.ref(27)
        f27 = f.ref(27)
        g27 = g.ref(27)
        h27 = h.ref(27)
        self.assertEqual(collatz(27), 82)
        self.assertIn(c27(), f27().callers)
        self.assertIn(c27(), g27().callers)
        self.assertIsNone(h27())
        with scope:
            g27.value = g27_value
            with self.assertRaises(AttributeError):
                _ = g27.value
            self.assertEqual(collatz(27), 13)
            self.assertIsNotNone(f27())  # still valid!
            self.assertIn(c27(), g27().callers)
            self.assertIn(c27(), h27().callers)
        self.assertIsNone(h27())  # still invalid in this scope!
        # potential optimization: unlift terminals (in no callers)
        
    def test_edges2(self):
        'create edge with if'
        f = mutates(lambda n: 3*n+1)
        g = mutates(lambda n: n&1)
        h = mutates(lambda n: n//2)
        c = mutates(lambda n: f(n) if g(n) else h(n))
        
        self._test_indirection(f, g, h, c, g27_value=False)
    
    def test_edges3(self):
        'create edge with function indirection'
        f = mutates(lambda n: 3*n+1)
        g = mutates(lambda n: f if n&1 else g)
        h = mutates(lambda n: n//2)
        c = mutates(lambda n: g(n)(n))
        
        self._test_indirection(f, g, h, c, g27_value=h)

if '__main__' == __name__:
    main()


class ShadowingTest(TestCase):
    def setUp(self):
        @mutates
        def a(n):
            return n

        @mutates
        def b(n):
            return a(n) + 1

        self.a, self.b = a, b

    def test_update_outside_scope_invalidates_callers(self):
        self.assertEqual(self.b(1), 2)
        self.a.ref(1).value = 10  # type: ignore[attr-defined]
        self.assertEqual(self.b(1), 11)

    def test_inplace_operator_outside_scope(self):
        self.assertEqual(self.a(2), 2)
        ref = self.a.ref(2)  # type: ignore[attr-defined]
        ref += 1
        self.assertEqual(self.a(2), 3)

    def test_repeated_inplace_operators_accumulate_within_scope(self):
        self.assertEqual(self.b(3), 4)
        ref = self.a.ref(3)  # type: ignore[attr-defined]
        with scope:
            ref += 1
            ref += 1
            self.assertEqual(self.a(3), 5)
            self.assertEqual(self.b(3), 6)
        self.assertEqual(self.b(3), 4)

    def test_exceptions_are_not_cached(self):
        calls = []

        @mutates
        def bad(n):
            calls.append(n)
            raise ValueError(n)

        for _ in range(2):
            with self.assertRaises(ValueError):
                bad(1)
        self.assertEqual(calls, [1, 1])


class ContextTest(TestCase):
    def test_call_graph_is_isolated_per_thread(self):
        import threading

        entered = threading.Event()
        release = threading.Event()

        @mutates
        def leaf(n):
            return n

        @mutates
        def slow(n):
            entered.set()
            release.wait(5)
            return n

        worker = threading.Thread(target=slow, args=(1,))
        worker.start()
        self.assertTrue(entered.wait(5))
        leaf(1)  # called while another thread is inside slow()
        release.set()
        worker.join()
        self.assertNotIn(slow.ref(1)(), leaf.ref(1)().callers)  # type: ignore[attr-defined]
