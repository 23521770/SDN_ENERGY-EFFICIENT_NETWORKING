"""Continuous ping evidence for transient loss during flow migration."""
import re
import signal
import subprocess


def ping_summary(text, interval=0.2):
    sent = re.search(r'(\d+) packets transmitted', text)
    loss = re.search(r'([\d.]+)% packet loss', text)
    received = sorted({int(seq) for seq in re.findall(r'bytes from [^\n]*icmp_seq=(\d+)', text)})
    if not sent or not loss:
        return dict(valid=False, loss_percent=None, max_missing_reply_seconds=None)
    sequence = [0] + received + [int(sent[1]) + 1]
    longest = max((b - a - 1 for a, b in zip(sequence, sequence[1:])), default=0)
    return dict(valid=True, loss_percent=float(loss[1]),
                max_missing_reply_seconds=round(longest * interval, 3))


class PingProbe:
    def __init__(self, source, target, file):
        self.source, self.target, self.file = source, target, file
        self.process = None

    def __enter__(self):
        with self.file.open('w') as stream:
            self.process = self.source.popen(['ping', '-D', '-n', '-i', '0.2', self.target.IP()],
                                             stdout=stream, stderr=subprocess.STDOUT)
        return self

    def __exit__(self, *args):
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
