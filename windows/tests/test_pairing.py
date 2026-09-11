import http.client
import json
import sys
import threading
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pairing import PairingServer


class PairingTests(unittest.TestCase):
    def setUp(self):
        self.now=100
        self.received=[]
        self.event=threading.Event()
        def paired(ip,name):
            self.received.append((ip,name))
            self.event.set()
        self.server=PairingServer('127.0.0.1',paired,clock=lambda:self.now)

    def tearDown(self):
        self.server.close()

    def post(self,data=None,token=None):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.port,timeout=3)
        try:
            body=json.dumps(data if data is not None else {'version':1,'device':'テストiPhone'})
            connection.request('POST','/pair',body.encode(),{'Authorization':'Bearer '+(token or self.server.token)})
            response=connection.getresponse()
            response.read()
            return response.status
        finally:
            connection.close()

    def test_pair_uses_peer_and_is_single_use(self):
        self.assertEqual(self.post({'version':1,'device':'iPhone','ip':'192.168.99.99'}),200)
        self.assertTrue(self.event.wait(1))
        self.assertEqual(self.received,[('127.0.0.1','iPhone')])
        self.assertEqual(self.post(),409)
        self.assertEqual(len(self.received),1)

    def test_invalid_token_does_not_consume(self):
        self.assertEqual(self.post(token='wrong'),403)
        self.assertEqual(self.post(),200)

    def test_expired(self):
        self.now=281
        self.assertEqual(self.post(),410)
        self.assertFalse(self.received)

    def test_invalid_payload_does_not_consume(self):
        for value in [[],{'version':2},{'version':1,'device':[]}]:
            self.assertEqual(self.post(value),400)
        self.assertEqual(self.post(),200)

    def test_close_releases_port(self):
        self.server.close()
        connection=http.client.HTTPConnection('127.0.0.1',self.server.port,timeout=1)
        with self.assertRaises(OSError):
            connection.request('GET','/')
        connection.close()
