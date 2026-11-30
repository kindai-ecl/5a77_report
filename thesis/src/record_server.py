#!/usr/bin/env python3
"""M5CoreS3 PCM recorder receiver. Python standard library only."""
import csv
import datetime as dt
import os
from pathlib import Path
import socketserver
import threading
import uuid
import wave

HOST = '0.0.0.0'
PORT = 8765
ROOT = Path(__file__).resolve().parent / 'factory_recordings'
CATEGORIES = {
    'kakou_start': '加工開始',
    'kakou_end': '加工終了',
    'dandori_start': '段取り開始',
    'dandori_end': '段取り終了',
    'factory_noise': '工場環境音',
}
RATE = 16000
MAX_SECONDS = 1800
CSV_LOCK = threading.Lock()

class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(15)
        try:
            header = bytearray()
            while not header.endswith(b'\n') and len(header) < 100:
                ch = self.request.recv(1)
                if not ch:
                    return
                header.extend(ch)
            parts = header.decode('ascii', errors='strict').strip().split(' ')
            if len(parts) != 2 or parts[0] != 'REC1' or parts[1] not in CATEGORIES:
                self.request.sendall(b'ERR invalid category\n')
                return
            category = parts[1]
            folder = ROOT / category
            folder.mkdir(parents=True, exist_ok=True)
            stamp = dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
            filename = f'{stamp}_{uuid.uuid4().hex[:6]}.wav'
            target = folder / filename
            temporary = folder / (filename + '.part')
            self.request.sendall(b'OK\n')
            total = 0
            max_bytes = RATE * 2 * MAX_SECONDS
            start = dt.datetime.now().astimezone()
            with wave.open(str(temporary), 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(RATE)
                while total < max_bytes:
                    try:
                        data = self.request.recv(min(8192, max_bytes - total))
                    except TimeoutError:
                        print('[TIMEOUT]', self.client_address, filename, flush=True)
                        break
                    if not data:
                        break
                    # Audio is 16-bit PCM; TCP boundaries may be odd, wave.writeframesraw accepts bytes.
                    wav.writeframesraw(data)
                    total += len(data)
            if total < 2:
                temporary.unlink(missing_ok=True)
                print('[EMPTY]', self.client_address, flush=True)
                return
            os.replace(temporary, target)
            duration = total / (RATE * 2)
            with CSV_LOCK:
                index = ROOT / 'recordings.csv'
                new = not index.exists()
                with index.open('a', newline='', encoding='utf-8-sig') as f:
                    writer = csv.writer(f)
                    if new:
                        writer.writerow(['recorded_at', 'category', 'label', 'filename', 'duration_sec', 'bytes', 'client_ip'])
                    writer.writerow([start.isoformat(), category, CATEGORIES[category], str(target.relative_to(ROOT)), f'{duration:.3f}', total, self.client_address[0]])
            print(f'[SAVED] {target} ({duration:.1f}s)', flush=True)
        except Exception as e:
            print(f'[ERROR] {self.client_address}: {e}', flush=True)

class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

if __name__ == '__main__':
    ROOT.mkdir(parents=True, exist_ok=True)
    print(f'Listening on {HOST}:{PORT}; save to {ROOT}', flush=True)
    with Server((HOST, PORT), Handler) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print('\nStopping server')
