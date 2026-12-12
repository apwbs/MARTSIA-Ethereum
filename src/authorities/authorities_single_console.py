"""
Starts every Authority in this console (as many as AUTHORITYn_NAME in .env):
  1. the setup of all of them, in parallel (authority.py: the Authorities wait for each other)
  2. if every setup succeeded, the key servers of all of them (authority_server.py), which keep running

If a setup fails, the others are stopped and no server starts. If a server stops, the others are stopped too.
The exit code is not 0 whenever something failed.

Run it from sh_files/ (sh authorities_Single_Console.sh does it).
"""
import os
import signal
import subprocess
import sys
import time

# src/ holds the authorities package
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from authorities.authorities_info import authorities_count  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def start(script, number):
    # Each process in its own process group, so it can be stopped with everything it started
    return subprocess.Popen([sys.executable, os.path.join(HERE, script), "-a", str(number)], start_new_session=True)


def stop_all(processes):
    for process in processes:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
    for process in processes:
        process.wait()


def main():
    count = authorities_count()
    if count == 0:
        sys.exit("❌ No AUTHORITYn_NAME in .env")

    # 1. Setup of every Authority, in parallel
    setups = {number: start("authority.py", number) for number in range(1, count + 1)}
    try:
        while any(p.poll() is None for p in setups.values()):
            failed = [n for n, p in setups.items() if p.poll() not in (None, 0)]
            if failed:
                stop_all(setups.values())
                sys.exit(f"❌ Setup failed for authority {failed[0]}: the other setups were stopped")
            time.sleep(1)
    except KeyboardInterrupt:
        stop_all(setups.values())
        sys.exit("Stopped")
    failed = [n for n, p in setups.items() if p.returncode != 0]
    if failed:
        sys.exit(f"❌ Setup failed for authorities {failed}")
    print(f"✅ Setup done for {count} authorities", flush=True)

    # 2. The key servers: they keep running; if one stops, the others are stopped too
    servers = {number: start("authority_server.py", number) for number in range(1, count + 1)}
    try:
        while True:
            stopped = [n for n, p in servers.items() if p.poll() is not None]
            if stopped:
                stop_all(servers.values())
                sys.exit(f"❌ The server of authority {stopped[0]} stopped: the other servers were stopped")
            time.sleep(1)
    except KeyboardInterrupt:
        stop_all(servers.values())
        print("Servers stopped")


if __name__ == "__main__":
    main()
