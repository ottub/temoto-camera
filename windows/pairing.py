"""Short-lived QR pairing; video continues over the existing RTSP protocol."""
import hmac
import ipaddress
import json
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlencode

import ifaddr

LAN_NETWORKS = tuple(ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))


def is_lan(value):
    try:
        address = ipaddress.IPv4Address(value)
        return any(address in network for network in LAN_NETWORKS)
    except ValueError:
        return False


def local_addresses(peer=None):
    preferred = None
    if peer and is_lan(peer):
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
            try:
                probe.connect((peer,9))  # Chooses a route; sends no datagram.
                preferred = probe.getsockname()[0]
            except OSError:
                pass
    addresses = {}
    for adapter in ifaddr.get_adapters():
        for item in adapter.ips:
            if isinstance(item.ip,str) and is_lan(item.ip):
                addresses[item.ip] = adapter.nice_name
    return sorted(addresses.items(),key=lambda item:(item[0]!=preferred,item[0]))


class PairingServer:
    def __init__(self,host,on_pair,lifetime=180,clock=time.monotonic):
        self.host,self.on_pair,self.clock = host,on_pair,clock
        self.token = secrets.token_urlsafe(24)
        self.expires = clock()+lifetime
        self.consumed = False
        self.lock = threading.Lock()
        self.closed = False
        pairing = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'
            def setup(self):
                super().setup()
                self.connection.settimeout(3)

            def log_message(self,*args):
                pass  # Do not log the one-time pairing token.

            def reply(self,code,data):
                body=json.dumps(data).encode()
                self.send_response(code)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(body)))
                self.send_header('Connection','close')
                self.send_header('Cache-Control','no-store')
                self.end_headers()
                self.wfile.write(body)
                self.close_connection=True

            def do_GET(self):
                self.reply(405,{'error':'Use HandCam to scan the QR code'})

            def do_POST(self):
                if self.path != '/pair':
                    self.reply(404,{'error':'not_found'})
                    return
                supplied=self.headers.get('Authorization','')
                if not hmac.compare_digest(supplied.encode(),('Bearer '+pairing.token).encode()):
                    self.reply(403,{'error':'invalid_token'})
                    return
                try:
                    length=int(self.headers.get('Content-Length','0'))
                    if not 0<length<=4096:
                        raise ValueError()
                    data=json.loads(self.rfile.read(length))
                    if not isinstance(data,dict) or data.get('version')!=1:
                        raise ValueError()
                    device=data.get('device','iPhone')
                    if not isinstance(device,str):
                        raise ValueError()
                except (ValueError,OSError):
                    self.reply(400,{'error':'invalid_request'})
                    return
                with pairing.lock:
                    if pairing.closed or pairing.clock()>=pairing.expires:
                        self.reply(410,{'error':'expired'})
                        return
                    if pairing.consumed:
                        self.reply(409,{'error':'already_paired'})
                        return
                    pairing.consumed=True
                # The TCP peer is the iPhone. Never accept a caller-supplied IP.
                try:
                    self.reply(200,{'paired':True,'version':1})
                finally:
                    pairing.on_pair(self.client_address[0],device[:80])

        self.server=HTTPServer((host,0),Handler)
        self.port=self.server.server_address[1]
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.1},daemon=True)
        self.thread.start()

    @property
    def url(self):
        return 'handcam://pair?'+urlencode({'v':'1','host':self.host,'port':self.port,'token':self.token})

    @property
    def remaining(self):
        return max(0,int(self.expires-self.clock()))

    def close(self):
        if not self.closed:
            self.closed=True
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(timeout=4)
