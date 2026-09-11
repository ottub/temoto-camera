import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QObject, Signal, QSettings
from PySide6.QtGui import QColor, QPainter, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                              QLabel, QPushButton, QLineEdit, QComboBox, QCheckBox)
from zeroconf import Zeroconf, ServiceBrowser, IPVersion

from protocol import ipv4, control
from receiver import Receiver
from pairing_dialog import PairingDialog


class Discovery(QObject):
    found = Signal(str,str,str)
    removed = Signal(str)
    error = Signal(str)

    def __init__(self):
        super().__init__()
        self.zc = self.browser = None
        self.stopped = False
        threading.Thread(target=self.start,daemon=True).start()

    def start(self):
        try:
            self.zc = Zeroconf(ip_version=IPVersion.V4Only)
            if not self.stopped:
                self.browser = ServiceBrowser(self.zc,'_handcam._tcp.local.',self)
        except Exception as error:
            self.error.emit(str(error))

    def add_service(self, zc, kind, name):
        self.update_service(zc,kind,name)

    def update_service(self, zc, kind, name):
        info = zc.get_service_info(kind,name,timeout=2000)
        if info:
            for address in info.parsed_addresses(IPVersion.V4Only):
                if not address.startswith('169.254.'):
                    self.found.emit(name, info.server.removesuffix('.local.'), address)

    def remove_service(self, zc, kind, name):
        self.removed.emit(name)

    def close(self):
        self.stopped = True
        if self.browser:
            self.browser.cancel()
        if self.zc:
            self.zc.close()


class Video(QWidget):
    fullscreen = Signal()
    def __init__(self):
        super().__init__()
        self.image = None
        self.setMinimumSize(480,270)

    def paintEvent(self,event):
        painter = QPainter(self)
        painter.fillRect(self.rect(),QColor('#000000'))
        if self.image is not None:
            size = self.image.size().scaled(self.size(),Qt.AspectRatioMode.KeepAspectRatio)
            x,y = (self.width()-size.width())//2,(self.height()-size.height())//2
            from PySide6.QtCore import QRect
            painter.drawImage(QRect(x,y,size.width(),size.height()),self.image)
        else:
            painter.setPen(QColor('#909baa'))
            painter.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,
                             'iPhoneでHandCamを開いてください\n同じWi-Fiのカメラを自動で探します')

    def mouseDoubleClickEvent(self,event):
        self.fullscreen.emit()


class Window(QMainWindow):
    control_done = Signal(str)
    def __init__(self,args):
        super().__init__()
        self.args = args
        self.receiver = None
        self.devices = {}
        self.auto_enabled = True
        self.settings = QSettings('HandCam','Receiver')
        self.setWindowTitle('手元カメラ')
        self.resize(1180,800)
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24,18,24,18)
        layout.setSpacing(14)
        header = QHBoxLayout()
        title = QLabel('手元カメラ')
        title.setStyleSheet('font-size: 26px; font-weight: 700; color: white;')
        header.addWidget(title)
        header.addWidget(QLabel('iPhoneの手元を、大きな画面で。'))
        header.addStretch()
        qr_button = QPushButton('QRで接続')
        qr_button.clicked.connect(self.show_pairing)
        header.addWidget(qr_button)
        self.full = QPushButton('全画面  F11')
        self.full.clicked.connect(self.toggle_full)
        header.addWidget(self.full)
        layout.addLayout(header)
        row = QHBoxLayout()
        self.devices_box = QComboBox()
        self.devices_box.addItem('カメラを探しています…',None)
        self.devices_box.setMinimumWidth(240)
        self.devices_box.activated.connect(self.select_device)
        row.addWidget(self.devices_box,1)
        self.ip = QLineEdit(str(self.settings.value('last_ip','')))
        self.ip.setPlaceholderText('iPhoneのIPアドレス')
        self.ip.setMaximumWidth(250)
        self.ip.returnPressed.connect(self.connect_ip)
        row.addWidget(self.ip)
        connect = QPushButton('接続')
        connect.setObjectName('primary')
        connect.clicked.connect(self.connect_ip)
        row.addWidget(connect)
        disconnect = QPushButton('切断')
        disconnect.clicked.connect(self.disconnect)
        row.addWidget(disconnect)
        layout.addLayout(row)
        self.video = Video()
        self.video.fullscreen.connect(self.toggle_full)
        layout.addWidget(self.video,1)
        self.connection = QLabel('同じWi-FiのiPhoneを探しています…')
        self.connection.setStyleSheet('color: #79e5c0; font-size: 15px;')
        layout.addWidget(self.connection)
        bottom = QHBoxLayout()
        self.stats = QLabel('映像未接続')
        bottom.addWidget(self.stats,1)
        self.fps = QComboBox()
        self.fps.addItems(['15 fps','30 fps','60 fps'])
        self.fps.setCurrentIndex(1)
        self.mono = QCheckBox('白黒')
        self.mono.setChecked(True)
        self.mode = QComboBox()
        self.mode.addItems(['ノート全体','拡大'])
        self.apply = QPushButton('iPhoneに反映')
        self.apply.clicked.connect(self.apply_control)
        self.apply.setEnabled(False)
        for widget in [self.fps,self.mono,self.mode,self.apply]:
            bottom.addWidget(widget)
        layout.addLayout(bottom)
        note = QLabel('Zoomでこのウィンドウを共有 → 「ビデオクリップ用に最適化」をオンにしてください。')
        note.setWordWrap(True)
        note.setStyleSheet('background: #243547; color: #d4e6f6; padding: 12px; border-radius: 8px;')
        layout.addWidget(note)
        self.setCentralWidget(root)
        self.pairing_dialog = None
        self.setStyleSheet('''QMainWindow,QWidget {background:#121b26; color:#bdcbd9; font-family:"Yu Gothic UI"; font-size:13px;}
            QLineEdit,QComboBox {background:#1e2b3b; border:1px solid #37495e; padding:9px; border-radius:6px;}
            QPushButton {background:#25364a; border:1px solid #3a5169; padding:9px 15px; border-radius:6px; color:white;}
            QPushButton:hover {background:#344c65;} QPushButton#primary {background:#146c59; border-color:#29997d;}
            QPushButton:disabled {color:#596979;}''')
        QShortcut(QKeySequence('F11'),self,self.toggle_full)
        QShortcut(QKeySequence('Escape'),self,lambda:self.showNormal())
        self.discovery = Discovery()
        self.discovery.found.connect(self.found)
        self.discovery.removed.connect(self.removed)
        self.discovery.error.connect(lambda _: self.connection.setText('自動発見を開始できません。IPアドレスを入力してください。'))
        self.control_done.connect(self.control_result)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(16)
        self.auto_timer = QTimer(self)
        self.auto_timer.setSingleShot(True)
        self.auto_timer.timeout.connect(self.auto_connect)
        self.sync_controls = True
        self.last_log = 0
        if args.ip:
            self.ip.setText(args.ip)
            QTimer.singleShot(100,self.connect_ip)
        if getattr(args,'pair',False):
            QTimer.singleShot(200,self.show_pairing)
        if args.quit_after:
            QTimer.singleShot(int(args.quit_after*1000),self.close)
        if args.screenshot:
            QTimer.singleShot(int(args.capture_after*1000),lambda:self.grab().save(args.screenshot))

    def found(self,name,label,address):
        self.devices[name] = (label,address)
        self.update_devices()
        if self.auto_enabled and not self.receiver:
            self.auto_timer.start(1500)

    def removed(self,name):
        self.devices.pop(name,None)
        self.update_devices()

    def update_devices(self):
        selected = self.receiver.ip if self.receiver else self.devices_box.currentData()
        self.devices_box.clear()
        if not self.devices:
            self.devices_box.addItem('カメラを探しています…',None)
        for label,address in self.devices.values():
            self.devices_box.addItem(f'{label}  ·  {address}',address)
        if selected:
            index = self.devices_box.findData(selected)
            if index >= 0:
                self.devices_box.setCurrentIndex(index)
            elif self.receiver:
                self.devices_box.addItem(f'接続先  ·  {selected}',selected)
                self.devices_box.setCurrentIndex(self.devices_box.count()-1)

    def auto_connect(self):
        if len(self.devices)==1 and self.auto_enabled and not self.receiver:
            self.ip.setText(next(iter(self.devices.values()))[1])
            self.connect_ip()

    def select_device(self,index):
        address = self.devices_box.itemData(index)
        if address:
            self.ip.setText(address)
            self.connect_ip()

    def show_pairing(self):
        self.auto_timer.stop()
        self.auto_enabled=False
        if self.pairing_dialog and self.pairing_dialog.isVisible():
            self.pairing_dialog.raise_()
            return
        peer=self.receiver.ip if self.receiver else self.ip.text()
        if self.pairing_dialog:
            self.pairing_dialog.deleteLater()
        self.pairing_dialog=PairingDialog(self,peer=peer)
        self.pairing_dialog.paired.connect(self.paired)
        self.pairing_dialog.show()

    def paired(self,address,name):
        self.devices['qr:'+address]=(name,address)
        self.ip.setText(address)
        self.connect_ip()

    def connect_ip(self):
        try:
            address = ipv4(self.ip.text())
        except ValueError:
            self.connection.setText('iPhoneに表示されたIPv4アドレスを入力してください（例：192.168.1.20）。')
            return
        self.disconnect()
        self.sync_controls = True
        self.settings.setValue('last_ip',address)
        self.receiver = Receiver(address)
        self.update_devices()
        self.receiver.start()
        self.apply.setEnabled(True)

    def disconnect(self):
        self.auto_enabled = False
        if self.receiver:
            self.receiver.close()
            self.receiver = None
        self.video.image = None
        self.video.update()
        self.connection.setText('切断しました')
        self.stats.setText('映像未接続')
        self.apply.setEnabled(False)

    def apply_control(self):
        if not self.receiver:
            return
        address = self.receiver.ip
        values = {'fps':[15,30,60][self.fps.currentIndex()], 'mono':self.mono.isChecked(),
                  'mode':['full','zoom'][self.mode.currentIndex()]}
        self.apply.setEnabled(False)
        def send():
            try:
                control(address,values)
                self.control_done.emit('設定を送信しました')
            except Exception:
                self.control_done.emit('設定を送信できませんでした。接続を確認してください。')
        threading.Thread(target=send,daemon=True).start()

    def control_result(self,message):
        self.apply.setEnabled(self.receiver is not None)
        self.connection.setText(message)

    def refresh(self):
        if not self.receiver:
            return
        image,info,metrics,message = self.receiver.snapshot()
        if image is not None:
            self.video.image = image
            self.video.update()
        if message == '接続中' and info.get('fps') and info.get('measuredFps'):
            requested, actual = info['fps'], info['measuredFps']
            if abs(requested-actual) > max(3,requested*.2):
                message += f'（iPhoneの指定 {requested}fps / 実測 {actual:.1f}fps）'
        self.connection.setText(message)
        if self.sync_controls and info:
            if info.get('fps') in [15,30,60]:
                self.fps.setCurrentIndex([15,30,60].index(info['fps']))
            self.mono.setChecked(bool(info.get('mono',True)))
            self.mode.setCurrentIndex(1 if info.get('mode')=='zoom' else 0)
            self.sync_controls = False
        if metrics:
            self.stats.setText(f'{metrics.get("transport","")}  ·  {metrics.get("width",0)}×{metrics.get("height",0)}  ·  '
                               f'{metrics.get("fps",0):.1f} fps  ·  {metrics.get("mbps",0):.2f} Mbps  ·  '
                               f'電池 {info.get("battery",0)*100:.0f}%')
        if self.args.metrics and time.monotonic()-self.last_log >= 1:
            record = dict(time=time.time(),status=message,**metrics,devices=len(self.devices),
                          frames=self.receiver.frames_count,reconnects=self.receiver.reconnects,
                          retries503=self.receiver.retries503)
            with open(self.args.metrics,'a',encoding='utf-8') as file:
                file.write(json.dumps(record,ensure_ascii=False)+'\n')
            self.last_log = time.monotonic()

    def toggle_full(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def closeEvent(self,event):
        if self.pairing_dialog:
            self.pairing_dialog.close()
        self.disconnect()
        self.discovery.close()
        event.accept()


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--ip')
    parser.add_argument('--pair',action='store_true')
    parser.add_argument('--quit-after',type=float,default=0)
    parser.add_argument('--screenshot')
    parser.add_argument('--capture-after',type=float,default=12)
    parser.add_argument('--metrics')
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName('HandCam')
    window = Window(args)
    window.show()
    sys.exit(app.exec())
