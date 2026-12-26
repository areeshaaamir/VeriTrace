"""Shows the verdict cache working. Run: python run_demo.py

Starts the gateway and the LangGraph Orchestrator, sends 6 requests and prints what happened.
Then it loads your images from the dataset folder and sends those too.
Uses Redis on localhost:6379. If Redis is not running, it uses a small in-memory stand-in.
"""
import base64
import io
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).parent
GATEWAY, ORCHESTRATOR = "http://127.0.0.1:8000", "http://127.0.0.1:8001"


def find_redis() -> str:
    import redis
    try:
        redis.Redis(port=6379, socket_connect_timeout=1).ping()
        print("Using the real Redis on port 6379")
        return "redis://127.0.0.1:6379/0"
    except redis.RedisError:
        from fakeredis import TcpFakeServer
        server = TcpFakeServer(("127.0.0.1", 6390))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print("Redis is NOT running: using an in-memory stand-in (start real Redis for your viva)")
        return "redis://127.0.0.1:6390/0"


def start(app: str, port: int, folder: Path, env: dict) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "uvicorn", app, "--port", str(port), "--log-level", "warning"]
                            + (["--factory"] if "create" in app else []),
                            cwd=folder, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_until_ready(url: str, process: subprocess.Popen) -> None:
    for _ in range(150):
        if process.poll() is not None:
            break
        try:
            if httpx.get(url + "/health", trust_env=False).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    sys.exit(f"{url} did not start. Is another program using that port?")


def picture() -> Image.Image:
    colours = np.random.default_rng(4).integers(0, 255, (12, 16, 3), dtype=np.uint8)
    return Image.fromarray(colours).resize((800, 600), Image.Resampling.BICUBIC)


def as_base64(image: Image.Image, quality: int) -> str:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality)
    return base64.b64encode(buffer.getvalue()).decode()


def load_dataset(env: dict, *options: str) -> None:
    subprocess.run([sys.executable, "load_dataset.py", *options], cwd=ROOT / "gateway", env=env,
                   check=True, stdout=subprocess.DEVNULL if options else None)


def dataset_images() -> list[Path]:
    types = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
    return [f for f in sorted((ROOT / "dataset").glob("*/*")) if f.suffix.lower() in types]


def show_dataset(client: httpx.Client, files: list[Path]) -> None:
    print(f"\n{'Your image':<36}{'Cache':<8}{'Time':>10}   Verdict")
    for file in files:
        with Image.open(file) as image:
            copy = as_base64(ImageOps.exif_transpose(image).convert("RGB"), 60)
        original = base64.b64encode(file.read_bytes()).decode()
        for name, data in ((file.name, original), (f"{file.name} (compressed)", copy)):
            began = time.perf_counter()
            response = client.post("/api/v1/verify", json={"image_b64": data})
            ms = (time.perf_counter() - began) * 1000
            response.raise_for_status()
            verdict = response.json().get("verdict", {})
            from_dataset = verdict.get("source") == "dataset"
            what = f"{verdict['label']} (your label)" if from_dataset else "sent to LangGraph for a full check"
            print(f"{name:<36}{response.headers['X-Cache']:<8}{ms:>7.0f} ms   {what}")


def main() -> None:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1",  # no __pycache__ folders
           "REDIS_URL": find_redis(), "ORCHESTRATOR_URL": ORCHESTRATOR,
           "CACHE_VERSION": f"demo-{uuid.uuid4().hex[:6]}", "CACHE_TTL_SECONDS": "300"}
    servers = []
    images = dataset_images()
    try:
        for app, port, folder, url in (("orchestrator.demo:create_demo_app", 8001, ROOT, ORCHESTRATOR),
                                       ("app.main:app", 8000, ROOT / "gateway", GATEWAY)):
            servers.append(start(app, port, folder, env))
            wait_until_ready(url, servers[-1])

        photo, edited = picture(), picture()
        edited.paste(photo.crop((0, 540, 60, 600)), (360, 120))
        steps = [
            ("New claim", {"text": "Free fuel for 30 days"}),
            ("Same claim, typed differently", {"text": "FREE  fuel for 30 days!!"}),
            ("Different number (3 days)", {"text": "Free fuel for 3 days"}),
            ("New photo", {"image_b64": as_base64(photo, 95)}),
            ("Same photo, compressed", {"image_b64": as_base64(photo, 60)}),
            ("Same photo, small edit", {"image_b64": as_base64(edited, 95)}),
        ]
        print(f"\n{'Request':<32}{'Cache':<8}{'Time':>10}   What happened")
        with httpx.Client(base_url=GATEWAY, timeout=30, trust_env=False,
                          headers={"X-API-Key": "premium-key-123"}) as client:
            for name, body in steps:
                began = time.perf_counter()
                response = client.post("/api/v1/verify", json=body)
                ms = (time.perf_counter() - began) * 1000
                response.raise_for_status()
                state = response.headers["X-Cache"]
                what = "saved verdict, no AI" if state == "HIT" else "LangGraph ran the checks"
                print(f"{name:<32}{state:<8}{ms:>7.0f} ms   {what}")

            if images:
                print("\nLoading your dataset:")
                load_dataset(env)
                show_dataset(client, images[:10])  # the first 10, to keep the demo short
                load_dataset(env, "--clear")  # leave nothing behind in Redis
        print("\nLangGraph verdicts and the 2 second wait are FAKE until the real AI services are connected.")
    finally:
        for server in servers:
            server.terminate()


if __name__ == "__main__":
    main()
