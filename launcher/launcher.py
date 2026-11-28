"""Churn404 launcher: starts the local server and opens the dashboard in the browser.

Works on Windows, Mac and Linux. Staff never need to open VS Code or a terminal.
Run it by double-clicking the file for your system (see the wrapper files next to this one).
It only listens on 127.0.0.1, so nothing leaves the computer. Standard library only.
"""
import argparse, signal, socket, subprocess, sys, time, webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent   # the churn404 folder, one level up from launcher/
ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=8000)
ap.add_argument("--out", default=str(HERE / "output"))
ap.add_argument("--no-browser", action="store_true", help="for testing: do not open a browser")
args = ap.parse_args()
URL = f"http://127.0.0.1:{args.port}"


def port_open():
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", args.port)) == 0


def _stop(signum, frame):
    raise KeyboardInterrupt


def main():
    signal.signal(signal.SIGTERM, _stop)
    print("Churn404")
    print("--------")
    queue = Path(args.out) / "queue.csv"
    if not queue.exists():
        print(f"Cannot find {queue}.")
        print("Ask your analyst to run the pipeline on the data file first, then open this again.")
        input("Press Enter to close...") if sys.stdin.isatty() else None
        return 1

    server = None
    if port_open():
        print(f"Churn404 is already running at {URL}")
    else:
        server = subprocess.Popen([sys.executable, str(HERE / "server.py"),
                                   "--out", args.out, "--port", str(args.port)], cwd=str(HERE))
        for _ in range(60):                       # wait up to 30 seconds for the server to answer
            if port_open() or server.poll() is not None:
                break
            time.sleep(0.5)
        if server.poll() is not None or not port_open():
            print("The server did not start. Check the messages above, or ask for help.")
            input("Press Enter to close...") if sys.stdin.isatty() else None
            return 1
        print(f"Churn404 is running at {URL}")

    if not args.no_browser:
        webbrowser.open(URL)
    print("Keep this window open while you use Churn404.")
    print("Close this window, or press Ctrl+C, to stop it.")
    try:
        while server is None or server.poll() is None:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        if server and server.poll() is None:
            server.terminate()
    print("Churn404 stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
