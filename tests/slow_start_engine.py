"""Stockfish that starts slowly: passes UCI between python-chess and the real process, but
holds back the first `uci` and the first `isready` by the given seconds each.

usage: slow_start_engine.py STOCKFISH SECONDS
"""

import subprocess
import sys
import threading
import time

engine = subprocess.Popen([sys.argv[1]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
seconds = float(sys.argv[2])


def forward_commands() -> None:
    held = set()
    for line in sys.stdin.buffer:
        command = line.strip()
        if command in (b"uci", b"isready") and command not in held:
            held.add(command)
            time.sleep(seconds)
        try:
            engine.stdin.write(line)
        except OSError:
            break
    engine.kill()


threading.Thread(target=forward_commands, daemon=True).start()
for line in engine.stdout:
    sys.stdout.buffer.write(line)
    sys.stdout.buffer.flush()
