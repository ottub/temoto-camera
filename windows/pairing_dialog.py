import io

import qrcode
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QComboBox, QPushButton

from pairing import PairingServer,local_addresses


class PairingDialog(QDialog):
    paired=Signal(str,str)
    incoming=Signal(int,str,str)

    def __init__(self,parent=None,peer=None):
        super().__init__(parent)
        self.setWindowTitle('iPhoneでQRを読み取って接続')
        self.setMinimumWidth(490)
        self.server=None
        self.generation=0
        self.addresses=local_addresses(peer)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(24,20,24,20)
        layout.setSpacing(12)
        title=QLabel('iPhoneの手元カメラで読み取る')
        title.setStyleSheet('font-size:20px;font-weight:600;')
        layout.addWidget(title)
        instructions=QLabel('iPhone：接続 →「PCのQRを読み取る」\nPCとiPhoneを同じWi-Fiにつないでください。')
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        self.network=QComboBox()
        for address,label in self.addresses:
            self.network.addItem(f'{address}  ·  {label}',address)
        layout.addWidget(self.network)
        self.qr=QLabel()
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr.setMinimumSize(350,350)
        self.qr.setStyleSheet('background:white;border-radius:8px;color:#111;padding:10px;')
        layout.addWidget(self.qr)
        self.state=QLabel()
        self.state.setWordWrap(True)
        layout.addWidget(self.state)
        self.refresh=QPushButton('QRを更新')
        self.refresh.clicked.connect(self.regenerate)
        layout.addWidget(self.refresh)
        note=QLabel('「PCのQRを読み取る」がiPhoneにない場合は、\niOS版HandCamをQR対応版へ更新してください。')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.network.currentIndexChanged.connect(self.regenerate)
        self.incoming.connect(self.connected)
        self.finished.connect(self.cleanup)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.regenerate()

    def regenerate(self):
        self.cleanup()
        host=self.network.currentData()
        if not host:
            self.qr.setText('Wi-FiまたはLANに接続してください')
            self.state.setText('このPCのLANアドレスが見つかりません。')
            return
        try:
            generation=self.generation
            self.server=PairingServer(host,lambda ip,name:self.incoming.emit(generation,ip,name))
            code=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=7,border=4)
            code.add_data(self.server.url)
            code.make(fit=True)
            buffer=io.BytesIO()
            code.make_image(fill_color='black',back_color='white').save(buffer,format='PNG')
            pixmap=QPixmap()
            pixmap.loadFromData(buffer.getvalue(),'PNG')
            self.qr.setPixmap(pixmap)
            self.tick()
        except OSError:
            self.qr.clear()
            self.state.setText('接続の待ち受けを開始できません。別のネットワークを選んでください。')

    def tick(self):
        if not self.server:
            return
        seconds=self.server.remaining
        if seconds:
            self.state.setText(f'読み取り待ち  ·  有効期限 {seconds//60}:{seconds%60:02d}\n'
                               '接続できない場合はWindowsのプライベートネットワークでHandCamの通信を許可してください。')
        else:
            self.cleanup()
            self.qr.clear()
            self.qr.setText('有効期限が切れました')
            self.state.setText('「QRを更新」を押して、もう一度読み取ってください。')

    def connected(self,generation,ip,name):
        if generation != self.generation or self.server is None:
            return
        self.paired.emit(ip,name)
        self.accept()

    def cleanup(self,*args):
        self.generation+=1
        if self.server:
            self.server.close()
            self.server=None
