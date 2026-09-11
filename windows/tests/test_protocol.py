import struct
import sys
import time
import unittest
import socket
import threading
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from protocol import RTPAssembler, RTSPClient, ipv4
from receiver import Receiver
import av


def rtp(seq,stamp,payload,marker=False):
    return struct.pack('!BBHII',128,96|(128 if marker else 0),seq,stamp,1)+payload


class ProtocolTests(unittest.TestCase):
    def test_single_nal(self):
        self.assertEqual(RTPAssembler().push(rtp(0,0,b'\x65abc',True)),b'\0\0\0\1\x65abc')

    def test_fu_a_and_sequence_wrap(self):
        a=RTPAssembler()
        self.assertIsNone(a.push(rtp(65535,0,b'\x7c\x85abc')))
        self.assertEqual(a.push(rtp(0,0,b'\x7c\x45def',True)),b'\0\0\0\1\x65abcdef')

    def test_loss_discards_damaged_frame(self):
        a=RTPAssembler()
        a.push(rtp(1,0,b'\x7c\x85abc'))
        self.assertIsNone(a.push(rtp(3,0,b'\x7c\x45def',True)))
        self.assertEqual(a.push(rtp(4,100,b'\x65key',True)),b'\0\0\0\1\x65key')

    def test_orphan_fragment(self):
        self.assertIsNone(RTPAssembler().push(rtp(1,0,b'\x7c\x45def',True)))

    def test_sps_pps_stap(self):
        data=b'\x78\0\2\x67a\0\2\x68b'
        self.assertEqual(RTPAssembler().push(rtp(1,0,data,True)),b'\0\0\0\1\x67a\0\0\0\1\x68b')

    def test_bad_short_packet(self):
        self.assertIsNone(RTPAssembler().push(b'bad'))

    def test_camera_stopped_distinct_from_disconnect(self):
        r=Receiver('127.0.0.1')
        r.info={'measuredFps':0}
        r.last_status=time.monotonic()
        self.assertEqual(r.snapshot()[3],'iPhone のアプリを前面に戻してください')
        r.last_status=0
        self.assertNotEqual(r.snapshot()[3],'iPhone のアプリを前面に戻してください')

    def test_metrics_do_not_spike_after_window_reset(self):
        r=Receiver('127.0.0.1')
        r.metrics={'transport':'RTSP / H.264','fps':30,'mbps':4}
        frame=av.VideoFrame(16,16,'rgb24')
        with patch('receiver.time.monotonic',return_value=100):
            r.publish(frame,'RTSP / H.264',1000,99.99,1)
        self.assertEqual(r.metrics['fps'],30)
        self.assertEqual(r.metrics['mbps'],4)

    def test_address_validation(self):
        self.assertEqual(ipv4('http://192.168.0.3:8080/'),'192.168.0.3')
        for value in ['not-an-ip','1.1.1.1;command','300.1.1.1']:
            with self.assertRaises(ValueError):
                ipv4(value)

    def test_ios_zero_address_and_split_response(self):
        client_socket,server_socket=socket.socketpair()
        requests=[]
        errors=[]
        def serve():
            try:
                stream=server_socket.makefile('rb')
                for method in ['DESCRIBE','SETUP','PLAY']:
                    line=stream.readline().decode().strip()
                    requests.append(line)
                    headers={}
                    while True:
                        row=stream.readline().decode().strip()
                        if not row:
                            break
                        k,v=row.split(':',1)
                        headers[k.lower()]=v.strip()
                    body=b'v=0\r\na=fmtp:96 sprop-parameter-sets=Z2QAKA==,aAE=\r\na=control:streamid=0\r\n' if method=='DESCRIBE' else b''
                    response=(f'RTSP/1.0 200 OK\r\nCSeq: {headers["cseq"]}\r\nContent-Base: rtsp://0.0.0.0:8554/live/\r\nSession: 9\r\nContent-Length: {len(body)}\r\n\r\n').encode()+body
                    for index in range(0,len(response),7):
                        server_socket.sendall(response[index:index+7])
            except Exception as error:
                errors.append(error)
            finally:
                server_socket.close()
        thread=threading.Thread(target=serve)
        thread.start()
        client=RTSPClient('192.168.0.2')
        try:
            with patch('protocol.socket.create_connection',return_value=client_socket):
                client.connect()
            self.assertIn('SETUP rtsp://192.168.0.2:8554/live/streamid=0 RTSP/1.0',requests)
            self.assertTrue(client.extra.startswith(b'\0\0\0\1'))
        finally:
            client.close()
            thread.join(timeout=5)
        self.assertFalse(errors)


if __name__=='__main__':
    unittest.main()
