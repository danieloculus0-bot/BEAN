import unittest
from bean.runtime.engineering_resources import EngineeringAdmission

G = 1024**3


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.data = [100, 50, 12*G, 5*G, 20*G]
        self.guard = EngineeringAdmission(lambda: tuple(self.data), lambda: self.now)

    def sample(self, idle=80):
        self.now += 10
        self.data[0] += 100
        self.data[1] += idle
        return self.guard.check()

    def ready(self):
        self.assertFalse(self.guard.check()['allowed'])
        self.assertFalse(self.sample()['allowed'])
        self.assertTrue(self.sample()['allowed'])

    def test_two_intervals(self):
        self.ready()
        for _ in range(5):
            self.assertTrue(self.guard.check()['allowed'])

    def test_cpu_overload_and_recovery(self):
        self.ready()
        self.assertEqual(self.sample(0)['reason'], 'cpu_busy')
        self.assertFalse(self.sample()['allowed'])
        self.assertTrue(self.sample()['allowed'])

    def test_memory_and_disk_immediately_defer(self):
        self.ready()
        self.data[3] = G
        self.assertFalse(self.guard.check()['allowed'])
        self.data[3] = 5*G
        self.assertFalse(self.sample()['allowed'])
        self.assertTrue(self.sample()['allowed'])
        self.data[4] = G
        self.assertFalse(self.guard.check()['allowed'])

    def test_stale_and_invalid_telemetry(self):
        self.ready()
        self.now += 61
        self.assertFalse(self.guard.check()['allowed'])
        self.data[0] = -1
        self.assertEqual(self.guard.check()['reason'], 'telemetry_unavailable')
        self.guard.sample = lambda: (_ for _ in ()).throw(OSError())
        self.assertFalse(self.guard.check()['allowed'])

    def test_live_reported_load_defers(self):
        self.data[3] = int(12*G*.148)
        self.assertFalse(self.guard.check()['allowed'])


if __name__ == '__main__':
    unittest.main()
