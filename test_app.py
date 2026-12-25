import unittest
import tempfile
from pathlib import Path
from app import connect, receive, deliver, replay, snapshot

lead = dict(id='a', name='Sam', email='sam@example.org')


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'test.sqlite'
        self.db = connect(self.path)
        self.addCleanup(lambda: self.db.close())
        self.assertEqual(receive(self.db, lead)[0], 202)

    def status(self):
        return snapshot(self.db, 'online')

    def test_repeat(self):
        for _ in range(100):
            self.assertEqual(receive(self.db, lead)[0], 200)
        self.assertEqual(self.status()['totals']['repeats'], 100)
        self.assertEqual(self.status()['totals']['accepted'], 1)

    def test_changed_payload(self):
        self.assertEqual(receive(self.db, dict(lead, name='Pat'))[0], 409)

    def test_validation(self):
        for data in (None, {}, dict(lead, email='bad'), dict(lead, name=3)):
            self.assertEqual(receive(self.db, data)[0], 400)

    def test_lost_reply(self):
        deliver(self.db, 'timeout', 0)
        self.assertEqual(self.status()['totals']['contacts'], 1)
        self.assertEqual(self.status()['totals']['queued'], 1)
        deliver(self.db, 'timeout', 2)
        self.assertEqual(self.status()['totals']['contacts'], 1)
        self.assertEqual(self.status()['events'][0]['state'], 'done')

    def test_restart(self):
        deliver(self.db, 'offline', 0)
        self.db.close()
        self.db = connect(self.path)
        deliver(self.db, 'online', 1)
        self.assertEqual(self.status()['totals']['queued'], 1)
        deliver(self.db, 'online', 2)
        self.assertEqual(self.status()['totals']['contacts'], 1)

    def test_old_retry_cannot_overwrite_new_name(self):
        deliver(self.db, 'offline', 0)
        receive(self.db, dict(lead, id='b', name='Pat', email=lead['email'].upper()))
        for t in (1, 2):
            deliver(self.db, 'online', t)
        self.assertEqual(self.status()['events'][0]['current_name'], 'Pat')
        self.assertEqual(self.status()['totals']['contacts'], 1)

    def test_review(self):
        for t in (0, 2, 6, 14, 35):
            deliver(self.db, 'offline', t)
        self.assertEqual(self.status()['events'][0]['attempts'], 4)
        self.assertEqual(replay(self.db), 1)
        deliver(self.db, 'online', 36)
        self.assertEqual(self.status()['totals']['contacts'], 1)


class ServerTest(unittest.TestCase):
    def test_http_retry(self):
        from app import Lab, Handler
        from threading import Thread
        from urllib.request import urlopen, Request
        import json
        import time

        with tempfile.TemporaryDirectory() as folder:
            with Lab(('127.0.0.1', 0), Handler) as server:
                def serve():
                    server.db = connect(Path(folder) / 'test.sqlite')
                    try:
                        server.serve_forever(0.05)
                    finally:
                        server.db.close()

                thread = Thread(target=serve, daemon=True)
                thread.start()
                base = f'http://127.0.0.1:{server.server_port}'

                def post(route, data):
                    request = Request(base + route, json.dumps(data).encode(),
                                      {'Content-Type': 'application/json'})
                    with urlopen(request, timeout=3) as response:
                        return response.status

                try:
                    with urlopen(base, timeout=3) as response:
                        self.assertIn(b'LeadGuard', response.read())
                    self.assertEqual(post('/mode', 'timeout'), 200)
                    self.assertEqual(post('/leads', lead), 202)
                    self.assertEqual(post('/leads', lead), 200)
                    for _ in range(25):
                        with urlopen(base + '/status', timeout=3) as response:
                            result = json.load(response)
                        if result['events'][0]['state'] == 'done':
                            break
                        time.sleep(0.2)
                    self.assertEqual(result['events'][0]['attempts'], 2)
                    self.assertEqual(result['totals'], dict(accepted=1, queued=0,
                                     review=0, contacts=1, repeats=1))
                finally:
                    server.shutdown()
                    thread.join()
