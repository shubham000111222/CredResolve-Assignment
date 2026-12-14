"""Take the README screenshots by driving the real app in a real browser.

Nothing here is staged: the script builds a throwaway database, runs the migrations, seeds the
demo leads, starts the API and the Streamlit dashboard, then drives Chromium through the actual
chat UI — typing into the real composer, waiting for the real streamed reply and the real trace
panel. The bubbles in `docs/screenshots/*.png` are responses from the running agent.

    python -m scripts.screenshots            # -> docs/screenshots/, then optimised to 1600px

Chromium comes from `@sparticuz/chromium` (bundled in the npm package, no CDN download) driven by
`puppeteer-core`. That build targets Amazon Linux, so its extra shared libraries are unpacked from
the same package into a temp dir and put on `LD_LIBRARY_PATH` — which is why this works in a
container with no browser, no fonts and no `nspr` installed.

One-time setup:

    npm install --prefix /tmp/browser puppeteer-core @sparticuz/chromium
    python -m scripts.screenshots --node-modules /tmp/browser/node_modules

If node or those packages are missing the script says so and exits 0 — a README image is not
worth a red build.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

OUT = Path("docs/screenshots")
DRIVER = Path(__file__).with_suffix(".mjs")
GIF_DRIVER = Path(__file__).with_name("hero_gif.mjs")
GIF = "hero.gif"
GIF_WIDTH = 1000
GIF_MAX_COLOURS = 96
MAX_WIDTH = 1400


def _inflate_libs(node_modules: Path, workdir: Path) -> Path | None:
    """Unpack @sparticuz/chromium's Amazon Linux libraries and return the lib dir."""
    tarball = node_modules / "@sparticuz" / "chromium" / "bin" / "al2023.tar.br"
    if not tarball.exists():
        return None
    target = workdir / "chromelibs"
    if target.exists():
        return target / "lib"
    import io
    import tarfile

    import brotli

    data = brotli.decompress(tarball.read_bytes())
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(target)  # noqa: S202 - our own package, fixed contents
    return target / "lib"


def _wait_for(url: str, timeout: float = 90.0) -> bool:
    import urllib.error
    import urllib.request

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:  # noqa: S310 - localhost
                if response.status < 500:
                    return True
        except (urllib.error.URLError, OSError, ValueError):
            time.sleep(1)
    return False


DIALOGUE: list[list[str]] = [
    [
        "Hi, what would the EMI be on the 450X with about ₹20,000 down?",
        "And what range do owners actually get in the city?",
    ],
    [
        "Is the Rizta good for a family of four? We do about 30 km a day.",
        "I'd like a test ride this Saturday in Kochi, morning if possible.",
        "The first one works, book it please.",
    ],
    [
        "How does this compare with the Ola S1? I'm weighing both.",
        "What does the warranty cover?",
    ],
    ["Honestly this is above my budget. Can you do a better rate for five units?"],
    ["Please stop messaging me, I'm not interested."],
]


def _warmup(base: str, leads: list[int]) -> list[dict]:
    """Hold a handful of real conversations through the API before the camera rolls.

    A dashboard with zeros everywhere is technically honest and tells a reader nothing. These
    turns are ordinary customer messages answered by the same agent the screenshots show; the
    point is that the numbers on the dashboard come from them.
    """
    import urllib.request

    transcript: list[dict] = []
    for lead_id, turns in zip(leads[1:], DIALOGUE, strict=False):
        for message in turns:
            body = json.dumps({"lead_id": lead_id, "message": message}).encode()
            request = urllib.request.Request(
                f"{base}/api/chat",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=45) as response:  # noqa: S310
                    payload = json.loads(response.read())
                transcript.append(
                    {
                        "lead_id": lead_id,
                        "message": message,
                        "reply": (payload.get("reply") or "")[:120],
                    }
                )
            except Exception as exc:  # noqa: BLE001 - warm-up is best effort
                transcript.append({"lead_id": lead_id, "message": message, "error": str(exc)})
    return transcript


def _spawn(command: list[str], env: dict[str, str], log: Path) -> subprocess.Popen:
    handle = log.open("wb")
    return subprocess.Popen(command, env=env, stdout=handle, stderr=handle)  # noqa: S603


def _run(command: list[str], env: dict[str, str]) -> None:
    proc = subprocess.run(
        command, env=env, capture_output=True, text=True, check=False
    )  # noqa: S603
    if proc.returncode != 0:
        raise SystemExit(f"{' '.join(command)} failed:\n{proc.stdout[-1500:]}{proc.stderr[-1500:]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Capture README screenshots")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--node-modules", type=Path, default=Path("node_modules"))
    parser.add_argument("--port", type=int, default=8011)
    parser.add_argument("--dashboard-port", type=int, default=8511)
    parser.add_argument("--no-gif", action="store_true", help="skip the hero animation")
    args = parser.parse_args(argv)

    if shutil.which("node") is None:
        print("node is not installed · cannot drive a browser · nothing written")
        return 0
    driver_packages = args.node_modules
    if not (driver_packages / "puppeteer-core").exists():
        print(
            f"puppeteer-core not found in {driver_packages} · nothing written\n"
            "  npm install --prefix /tmp/browser puppeteer-core @sparticuz/chromium\n"
            "  python -m scripts.screenshots --node-modules /tmp/browser/node_modules"
        )
        return 0

    workdir = Path(tempfile.mkdtemp(prefix="aria-shots-"))
    db_path = workdir / "shots.db"
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{db_path}",
        "APP_ENV": "local",
        "ADMIN_TOKEN": "shots-token",
        "OUTBOUND_MODE": "simulated",
        "EMBEDDING_PROVIDER": os.environ.get("EMBEDDING_PROVIDER", "hash"),
        "ENABLE_SCHEDULER": "false",
    }

    python = sys.executable
    _run([python, "-m", "alembic", "upgrade", "head"], env)
    _run([python, "-m", "scripts.seed", "--if-empty"], env)
    _run([python, "-m", "scripts.reindex_kb"], env)

    api_log = workdir / "api.log"
    dash_log = workdir / "dashboard.log"
    api = _spawn(
        [
            python,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(args.port),
            "--log-level",
            "warning",
        ],
        env,
        api_log,
    )
    dashboard = _spawn(
        [
            python,
            "-m",
            "streamlit",
            "run",
            "dashboard/main.py",
            "--server.port",
            str(args.dashboard_port),
            "--server.address",
            "127.0.0.1",
            "--server.headless",
            "true",
            "--browser.gatherUsageStats",
            "false",
        ],
        env,
        dash_log,
    )

    try:
        if not _wait_for(f"http://127.0.0.1:{args.port}/healthz"):
            print(api_log.read_text()[-1500:])
            raise SystemExit("API did not come up")
        dashboard_ok = _wait_for(
            f"http://127.0.0.1:{args.dashboard_port}/_stcore/health", timeout=120
        )
        if not dashboard_ok:
            print("dashboard did not come up; skipping that shot")

        import urllib.request

        with urllib.request.urlopen(  # noqa: S310 - localhost
            f"http://127.0.0.1:{args.port}/api/leads?limit=10", timeout=20
        ) as response:
            leads = json.loads(response.read())["leads"]
        lead_ids = [row["id"] for row in leads]
        warmup = _warmup(f"http://127.0.0.1:{args.port}", lead_ids)
        demo_lead = next((row["id"] for row in leads if not row.get("do_not_contact")), lead_ids[0])
        gif_lead = next(
            (
                row["id"]
                for row in leads
                if not row.get("do_not_contact") and row["id"] != demo_lead
            ),
            demo_lead,
        )
        dnd_lead = next((row["id"] for row in leads if row.get("do_not_contact")), demo_lead)
        print(f"warm-up: {len(warmup)} turns across {len(lead_ids[1:5])} leads")
        (args.out).mkdir(parents=True, exist_ok=True)

        libs = _inflate_libs(driver_packages, workdir)
        node_env = dict(env)
        if libs:
            node_env["LD_LIBRARY_PATH"] = f"{libs}:{node_env.get('LD_LIBRARY_PATH', '')}"
        node_env["NODE_PATH"] = str(driver_packages)

        # ESM resolves relative to the importing file, so the driver runs beside node_modules.
        staged = driver_packages.parent / "_aria_screenshots.mjs"
        shutil.copyfile(DRIVER, staged)

        config = {
            "chatUrl": f"http://127.0.0.1:{args.port}/?lead={demo_lead}",
            "dndUrl": f"http://127.0.0.1:{args.port}/?lead={dnd_lead}",
            "inboxUrl": f"http://127.0.0.1:{args.port}/inbox",
            "dashboardUrl": f"http://127.0.0.1:{args.dashboard_port}/",
            "outDir": str(args.out.resolve()),
            "adminToken": env["ADMIN_TOKEN"],
        }
        if not dashboard_ok:
            config["dashboardUrl"] = f"http://127.0.0.1:{args.port}/"
        proc = subprocess.run(  # noqa: S603
            ["node", str(staged), json.dumps(config)],
            env=node_env,
            capture_output=True,
            text=True,
            check=False,
        )
        print(proc.stdout.strip())
        if proc.returncode != 0:
            print(proc.stderr[-2000:])
            raise SystemExit("browser driver failed")

        if not args.no_gif:
            staged_gif = driver_packages.parent / "_aria_hero_gif.mjs"
            shutil.copyfile(GIF_DRIVER, staged_gif)
            frames_dir = workdir / "frames"
            timings = workdir / "frames.json"
            gif_config = dict(config)
            gif_config.update(
                {
                    # A lead with an empty thread, so the recording starts from a clean screen.
                    "url": f"http://127.0.0.1:{args.port}/?lead={gif_lead}",
                    "outDir": str(frames_dir),
                    "framesJson": str(timings),
                }
            )
            proc = subprocess.run(  # noqa: S603
                ["node", str(staged_gif), json.dumps(gif_config)],
                env=node_env,
                capture_output=True,
                text=True,
                check=False,
            )
            print(proc.stdout.strip())
            if proc.returncode == 0:
                _assemble_gif(frames_dir, timings, args.out / GIF)
            else:
                print(proc.stderr[-1200:])
            staged_gif.unlink(missing_ok=True)
    finally:
        for process in (api, dashboard):
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:  # pragma: no cover - teardown
                process.kill()
        staged = driver_packages.parent / "_aria_screenshots.mjs"
        staged.unlink(missing_ok=True)

    _optimise(args.out)
    print(f"wrote {args.out}")
    return 0


def _assemble_gif(frames_dir: Path, timings: Path, out: Path) -> None:
    """Turn the screencast frames into one GIF, keeping the real pacing.

    Screencast frames arrive when the page changes, not on a clock, so each frame carries its own
    duration from the gap to the next one. PIL takes a duration list, which is why the animation
    is assembled here rather than with a single `-delay` for every frame.
    """
    from PIL import Image

    records = json.loads(timings.read_text())["frames"]
    if len(records) < 4:
        print("gif: too few frames captured, skipping")
        return

    images: list[Image.Image] = []
    durations: list[int] = []
    seen: set[int] = set()
    for current, following in zip(records, records[1:] + [records[-1]], strict=False):
        source = frames_dir / current["name"]
        if not source.exists():
            continue
        gap = (following["at"] - current["at"]) if following is not current else 400
        raw = source.read_bytes()
        # The screencast fires on every paint, including repaints that look identical. Drop the
        # duplicates and hand their time to the frame still on screen.
        fingerprint = hash(raw)
        if fingerprint in seen:
            if durations:
                durations[-1] = min(durations[-1] + max(0, int(gap or 0)), 1400)
            continue
        seen.add(fingerprint)
        frame = Image.open(source).convert("RGB")
        scale = GIF_WIDTH / frame.width
        frame = frame.resize((GIF_WIDTH, int(frame.height * scale)), Image.LANCZOS)
        frame = frame.convert("P", palette=Image.ADAPTIVE, colors=GIF_MAX_COLOURS)
        images.append(frame)
        durations.append(max(40, min(int(gap or 60), 700)))

    if not images:
        print("gif: no usable frames")
        return
    images[0].save(
        out,
        save_all=True,
        append_images=images[1:],
        duration=durations,
        loop=0,
        optimize=True,
        disposal=2,
    )
    # ImageMagick's frame differencing shaves a third off again where it is available.
    if shutil.which("convert") is not None:
        squeezed = out.with_suffix(".opt.gif")
        subprocess.run(  # noqa: S603
            ["convert", str(out), "-layers", "Optimize", str(squeezed)],
            check=False,
            capture_output=True,
        )
        if squeezed.exists() and squeezed.stat().st_size < out.stat().st_size:
            squeezed.replace(out)
        squeezed.unlink(missing_ok=True)
    print(f"gif: {len(images)} frames · {out.stat().st_size / 1_000_000:.1f} MB · {out}")


def _optimise(out: Path) -> None:
    """Keep the PNGs reviewable: half the pixels, none of the metadata."""
    if shutil.which("convert") is None:
        return
    for png in sorted(out.glob("*.png")):
        subprocess.run(  # noqa: S603
            ["convert", str(png), "-strip", "-resize", f"{MAX_WIDTH}x", str(png)],
            check=False,
            capture_output=True,
        )


if __name__ == "__main__":
    raise SystemExit(main())
