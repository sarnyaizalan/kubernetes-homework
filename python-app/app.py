import logging
import os
import socket
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import Flask, jsonify, request

VERSION = "1.0"
MAX_SECONDS = 15

app = Flask(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def is_prime(n):
    if n < 2:
        return False
    i = 2
    while i * i <= n:
        if n % i == 0:
            return False
        i += 1
    return True


@app.route("/api/message")
def message():
    return jsonify(message="Hello from Python!", application="Kubernetes homework")


@app.route("/api/info")
def info():
    return jsonify(hostname=socket.gethostname(), version=VERSION)


@app.route("/api/compute")
def compute():
    seconds = min(max(float(request.args.get("seconds", 5)), 0), MAX_SECONDS)
    start = time.time()
    n = 2
    count = 0
    while time.time() - start < seconds:
        if is_prime(n):
            count += 1
        n += 1
    return jsonify(
        hostname=socket.gethostname(),
        execution_time=round(time.time() - start, 2),
        calculation="prime numbers",
        result=count,
    )


@app.route("/health")
def health():
    return jsonify(status="ok"), 200


def run_load_generator():
    backend_url = os.environ["BACKEND_URL"]
    interval = float(os.environ["REQUEST_INTERVAL"])
    duration = float(os.environ["COMPUTE_DURATION"])
    concurrency = int(os.environ["CONCURRENT_REQUESTS"])
    logging.info(
        "Load generator: url=%s interval=%s duration=%s concurrency=%s",
        backend_url, interval, duration, concurrency,
    )

    def send_request(_):
        try:
            response = requests.get(
                f"{backend_url}/api/compute",
                params={"seconds": duration},
                timeout=MAX_SECONDS + 30,
            )
            logging.info("%s %s", response.status_code, response.text.strip())
        except requests.RequestException as error:
            logging.error("Request failed: %s", error)

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        while True:
            list(executor.map(send_request, range(concurrency)))
            time.sleep(interval)


if __name__ == "__main__":
    mode = os.environ.get("APP_MODE", "server")
    if mode == "server":
        app.run(host="0.0.0.0", port=5000, threaded=True)
    elif mode == "load-generator":
        run_load_generator()
    else:
        raise SystemExit(f"Unknown APP_MODE: {mode}")
