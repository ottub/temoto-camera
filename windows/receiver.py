import threading
import time
import urllib.request

import av
from PySide6.QtGui import QImage

from protocol import RTSPClient, status


class Receiver:
    """Single-slot mailbox: never queue decoded video in the UI event loop."""
    def __init__(self, ip, fallback=True):
        self.ip, self.fallback = ip, fallback
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.latest = None
        self.info = {}
        self.message = '接続しています…'
        self.metrics = {}
        self.last_frame = 0
        self.last_status = 0
        self.client = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.poller = threading.Thread(target=self.poll, daemon=True)
        self.frames_count = 0
        self.total_bytes = 0
        self.reconnects = 0
        self.retries503 = 0

    def start(self):
        self.thread.start()
        self.poller.start()

    def poll(self):
        while not self.stop.is_set():
            try:
                info = status(self.ip)
                with self.lock:
                    self.info = info
                    self.last_status = time.monotonic()
            except Exception:
                pass
            self.stop.wait(1)

    def notice(self, value):
        with self.lock:
            self.message = value

    def publish(self, frame, transport, byte_count, start, count):
        rgb = frame.reformat(format='rgb24')
        plane = rgb.planes[0]
        image = QImage(bytes(plane), rgb.width, rgb.height, plane.line_size, QImage.Format.Format_RGB888).copy()
        now = time.monotonic()
        with self.lock:
            self.latest = image
            self.last_frame = now
            self.message = '接続中'
            self.frames_count += 1
            elapsed = now-start
            # Retain the previous window during the first 750ms of a new one.
            # A single jittery frame must not be reported as a 60/100fps burst.
            same_transport = self.metrics.get('transport') == transport
            fps = self.metrics.get('fps',0) if same_transport else 0
            mbps = self.metrics.get('mbps',0) if same_transport else 0
            if elapsed >= .75:
                fps = count/elapsed
                mbps = byte_count*8/elapsed/1e6
            self.metrics = {'transport':transport, 'width':rgb.width, 'height':rgb.height,
                            'fps':fps, 'mbps':mbps}

    def rtsp(self):
        client = RTSPClient(self.ip, self.stop, self.notice)
        self.client = client
        try:
            client.connect()
            self.retries503 += client.retries
            client.retries = 0
            decoder = av.CodecContext.create('h264','r')
            decoder.extradata = client.extra
            decoder.thread_count = 2
            start = time.monotonic()
            count, base_bytes = 0, client.bytes_received
            last_decoded = time.monotonic()
            for access_unit in client.frames():
                try:
                    frames = decoder.decode(av.Packet(access_unit))
                except av.error.InvalidDataError:
                    if time.monotonic() - last_decoded > 4:
                        raise ConnectionError('H.264 frames could not be decoded')
                    continue  # Mid-GOP join: wait for next in-band IDR.
                for frame in frames:
                    last_decoded = time.monotonic()
                    count += 1
                    self.publish(frame,'RTSP / H.264',client.bytes_received-base_bytes,start,count)
                if time.monotonic()-start >= 2:
                    start, count, base_bytes = time.monotonic(),0,client.bytes_received
        finally:
            self.retries503 += client.retries
            self.total_bytes += client.bytes_received
            client.close()

    def mjpeg(self):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f'http://{self.ip}:8080/stream.mjpg', timeout=4) as stream:
            start, count, received = time.monotonic(),0,0
            decoder = av.CodecContext.create('mjpeg','r')
            while not self.stop.is_set():
                line = stream.readline(4096)
                if not line:
                    raise ConnectionError('MJPEG ended')
                if not line.startswith(b'--frame'):
                    continue
                size = 0
                while True:
                    line = stream.readline(4096)
                    if line in (b'\r\n',b'\n'):
                        break
                    if not line:
                        raise ConnectionError('MJPEG header ended')
                    if line.lower().startswith(b'content-length:'):
                        size = int(line.split(b':')[1])
                if not 0 < size <= 16*1024*1024:
                    raise ValueError('Invalid JPEG size')
                data = stream.read(size)
                if len(data) != size:
                    raise ConnectionError('Incomplete JPEG')
                received += len(data)
                for frame in decoder.decode(av.Packet(data)):
                    count += 1
                    self.publish(frame,'MJPEG（予備）',received,start,count)
                if time.monotonic()-start >= 2:
                    start,count,received = time.monotonic(),0,0

    def run(self):
        failures = 0
        while not self.stop.is_set():
            began = time.monotonic()
            try:
                self.rtsp()
            except Exception as error:
                if self.stop.is_set():
                    break
                if self.last_frame > began:
                    failures = 0
                failures += 1
                self.notice(f'再接続を待っています… ({type(error).__name__})')
                if failures >= 3 and self.fallback:
                    try:
                        self.notice('予備のMJPEG接続を試しています…')
                        self.mjpeg()
                    except Exception:
                        pass
                self.reconnects += 1
                self.stop.wait([1,2,5][min(failures-1,2)])

    def snapshot(self):
        with self.lock:
            image, self.latest = self.latest, None
            info, metrics, message = self.info.copy(),self.metrics.copy(),self.message
            now = time.monotonic()
            if now-self.last_status < 4 and info.get('measuredFps') == 0:
                message = 'iPhone のアプリを前面に戻してください'
            elif self.last_frame and now-self.last_frame > 3:
                message = '映像が途切れています。自動再接続しています…'
            if now-self.last_frame > 3:
                metrics['fps'] = 0
            return image,info,metrics,message

    def close(self):
        self.stop.set()
        if self.client:
            self.client.close()
