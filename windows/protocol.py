"""HandCam TCP client. No iOS changes or external RTSP service required."""
import base64
import ipaddress
import json
import re
import socket
import struct
import threading
import urllib.request


def ipv4(value):
    value = value.strip()
    if '://' in value:
        from urllib.parse import urlsplit
        value = urlsplit(value).hostname or ''
    return str(ipaddress.IPv4Address(value))


def status(ip):
    # LAN requests must not be routed through the user's HTTP proxy.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            f'http://{ip}:8080/status', timeout=2) as response:
        data = json.loads(response.read(65536))
    if not isinstance(data, dict) or 'measuredFps' not in data:
        raise ValueError('HandCam の状態データではありません')
    return data


def control(ip, values):
    request = urllib.request.Request(f'http://{ip}:8080/control',
        data=json.dumps(values).encode(), headers={'Content-Type': 'application/json'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=3) as response:
        return json.loads(response.read(65536))


class RTPAssembler:
    def __init__(self):
        self.units = []
        self.fragment = None
        self.timestamp = None
        self.sequence = None
        self.damaged = False

    def push(self, packet):
        if len(packet) < 12 or packet[0] >> 6 != 2:
            return None
        seq, stamp = struct.unpack_from('!HI', packet, 2)
        if self.timestamp != stamp:
            self.units, self.fragment, self.damaged = [], None, False
            self.timestamp = stamp
        if self.sequence is not None and seq != (self.sequence + 1) % 65536:
            self.damaged = True
        self.sequence = seq
        offset = 12 + (packet[0] & 15) * 4
        if packet[0] & 16:
            if len(packet) < offset + 4:
                return None
            offset += 4 + struct.unpack_from('!H', packet, offset + 2)[0] * 4
        end = len(packet) - (packet[-1] if packet[0] & 32 else 0)
        payload = packet[offset:end]
        if not payload:
            return None
        kind = payload[0] & 31
        if 1 <= kind <= 23:
            self.units.append(payload)
        elif kind == 28 and len(payload) > 2:
            if payload[1] & 128:
                self.fragment = bytearray([(payload[0] & 224) | (payload[1] & 31)])
            if self.fragment is not None:
                self.fragment.extend(payload[2:])
                if payload[1] & 64:
                    self.units.append(bytes(self.fragment))
                    self.fragment = None
            else:
                self.damaged = True
        elif kind == 24:
            pos = 1
            while pos + 2 <= len(payload):
                size = int.from_bytes(payload[pos:pos+2], 'big')
                pos += 2
                if not size or pos + size > len(payload):
                    self.damaged = True
                    break
                self.units.append(payload[pos:pos+size])
                pos += size
        if packet[1] & 128:
            result = b''.join(b'\x00\x00\x00\x01' + n for n in self.units)
            valid = not self.damaged and self.fragment is None
            self.units = []
            return result if valid and result else None
        return None


class RTSPClient:
    def __init__(self, ip, stop=None, notice=lambda text: None):
        self.ip = ipv4(ip)
        self.stop = stop or threading.Event()
        self.notice = notice
        self.sock = None
        self.buffer = bytearray()
        self.cseq = 0
        self.session = None
        self.bytes_received = 0
        self.retries = 0

    def read(self, n):
        while len(self.buffer) < n:
            if self.stop.is_set():
                raise InterruptedError()
            data = self.sock.recv(65536)
            if not data:
                raise ConnectionError('映像接続が終了しました')
            self.bytes_received += len(data)
            self.buffer.extend(data)
        value = bytes(self.buffer[:n])
        del self.buffer[:n]
        return value

    def response(self):
        while b'\r\n\r\n' not in self.buffer:
            if len(self.buffer) > 65536:
                raise ValueError('RTSP header too large')
            self.buffer.extend(self.sock.recv(8192) or self._closed())
        index = self.buffer.index(b'\r\n\r\n')
        head = self.read(index + 4).decode('utf-8')
        lines = head.split('\r\n')
        headers = {k.lower(): v.strip() for k, v in
                   (line.split(':', 1) for line in lines[1:] if ':' in line)}
        size = int(headers.get('content-length', '0'))
        if size > 1024 * 1024:
            raise ValueError('RTSP response too large')
        return int(lines[0].split()[1]), headers, self.read(size)

    @staticmethod
    def _closed():
        raise ConnectionError('RTSP connection closed')

    def request(self, method, url=None, headers=None):
        self.cseq += 1
        fields = {'CSeq': str(self.cseq), 'User-Agent': 'HandCam-Windows/0.1'}
        if self.session:
            fields['Session'] = self.session
        fields.update(headers or {})
        text = f'{method} {url or self.url} RTSP/1.0\r\n'
        text += ''.join(f'{k}: {v}\r\n' for k, v in fields.items()) + '\r\n'
        self.sock.sendall(text.encode())
        return self.response()

    def connect(self):
        self.url = f'rtsp://{self.ip}:8554/live'
        self.sock = socket.create_connection((self.ip, 8554), timeout=3)
        self.sock.settimeout(4)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for attempt in range(6):
            code, headers, body = self.request('DESCRIBE', headers={'Accept': 'application/sdp'})
            if code == 200:
                break
            if code != 503 or attempt == 5:
                raise ConnectionError(f'DESCRIBE: {code}')
            self.retries += 1
            self.notice('iPhoneの映像準備を待っています…')
            if self.stop.wait(1):
                raise InterruptedError()
        sdp = body.decode()
        sets = re.search(r'sprop-parameter-sets=([^;\s]+)', sdp)
        self.extra = b''.join(b'\x00\x00\x00\x01' + base64.b64decode(s)
                              for s in sets.group(1).split(',')) if sets else b''
        tracks = re.findall(r'^a=control:(.+)', sdp, re.M)
        track = next((t.strip() for t in tracks if t.strip() != '*'), 'streamid=0')
        # iOS Content-Base uses 0.0.0.0. Always preserve the connected IPv4.
        if track.startswith('rtsp://'):
            from urllib.parse import urlsplit
            track = urlsplit(track).path.lstrip('/')
            target = f'rtsp://{self.ip}:8554/{track}'
        else:
            target = self.url + '/' + track
        code, headers, _ = self.request('SETUP', target,
                                       {'Transport': 'RTP/AVP/TCP;unicast;interleaved=0-1'})
        if code != 200:
            raise ConnectionError(f'SETUP: {code}')
        self.session = headers.get('session', '').split(';')[0]
        code, _, _ = self.request('PLAY')
        if code != 200:
            raise ConnectionError(f'PLAY: {code}')

    def frames(self):
        assembler = RTPAssembler()
        while not self.stop.is_set():
            if self.read(1) != b'$':
                raise ValueError('Invalid interleaved frame')
            channel, length = struct.unpack('!BH', self.read(3))
            packet = self.read(length)
            if channel == 0:
                frame = assembler.push(packet)
                if frame:
                    yield frame

    def close(self):
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.sock.close()
