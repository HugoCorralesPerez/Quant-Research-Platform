"""Record docs/assets/demo.mp4 and demo.gif: a tour of the running application.

    uv run --with playwright python scripts/record_video.py

Everything on screen is the real application with the data included in the repository. The script moves
the mouse and adds two things that the application does not have: a visible pointer and the captions at
the bottom. The figures in the captions are read from the experiments, not typed. It needs Google Chrome
and ffmpeg.
"""

from __future__ import annotations

import asyncio
import base64
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

from screenshots import CHROME, ROOT, URL, running_application

from qrp.reporting.document import pct

try:
    from playwright.async_api import CDPSession, Locator, Page, async_playwright
except ModuleNotFoundError:
    raise SystemExit(
        "run it with: uv run --with playwright python scripts/record_video.py"
    ) from None

OUT = ROOT / "docs" / "assets"
WIDTH, HEIGHT = 1440, 900
GIF_SECONDS = (0.0, 24.0)
OVERLAY = """
(() => {
  if (window.top !== window) return;
  const start = () => {
    const box = document.createElement("div");
    box.style.cssText = "position:fixed;inset:0;z-index:2147483647;pointer-events:none";
    const text = document.createElement("div");
    text.style.cssText =
      "position:absolute;left:50%;bottom:34px;transform:translateX(-50%);width:max-content;max-width:1100px;" +
      "padding:13px 24px;background:#f2f0ea;color:#111214;border-radius:4px;text-align:center;" +
      "font:500 23px/1.35 'IBM Plex Sans',sans-serif;box-shadow:0 6px 30px rgb(0 0 0/.55);opacity:0;" +
      "transition:opacity .25s";
    const pointer = document.createElement("div");
    pointer.style.cssText = "position:absolute;left:0;top:0;width:26px;height:26px";
    pointer.innerHTML =
      '<svg width="26" height="26" viewBox="0 0 26 26"><path d="M4 2v19l5-4.6 3.2 7.2 3.4-1.5-3.1-7H20z"' +
      ' fill="#fff" stroke="#111" stroke-width="1.5" stroke-linejoin="round"/></svg>';
    box.append(text, pointer);
    document.documentElement.append(box);
    const place = (x, y) => (pointer.style.transform = `translate(${x - 4}px,${y - 2}px)`);
    addEventListener("mousemove", (e) => place(e.clientX, e.clientY), true);
    place(720, 450);
    window.__caption = (value) => {
      text.style.opacity = value ? "1" : "0";
      if (value) text.textContent = value;
    };
  };
  if (document.documentElement) start();
  else addEventListener("DOMContentLoaded", start);
})();
"""
SCROLL = """
([to, ms]) => new Promise((done) => {
  const main = document.querySelector("main");
  const box = main && main.scrollHeight > main.clientHeight ? main : document.scrollingElement;
  const from = box.scrollTop;
  const began = performance.now();
  const step = (now) => {
    const t = Math.min(1, (now - began) / ms);
    box.scrollTop = from + (to - from) * (t < 0.5 ? 2 * t * t : 1 - (2 - 2 * t) ** 2 / 2);
    if (t < 1) requestAnimationFrame(step);
    else done();
  };
  requestAnimationFrame(step);
})
"""


def get(path: str) -> Any:
    with urllib.request.urlopen(URL + path, timeout=30) as r:
        return json.load(r)


class Camera:
    """Keeps every frame that Chrome paints, with its time."""

    def __init__(self, cdp: CDPSession, folder: Path) -> None:
        self.cdp, self.folder = cdp, folder
        self.frames: list[tuple[float, Path]] = []
        self.tasks: set[asyncio.Task[Any]] = set()

    async def start(self) -> None:
        self.cdp.on("Page.screencastFrame", self._frame)
        await self.cdp.send(
            "Page.startScreencast",
            {"format": "jpeg", "quality": 95, "maxWidth": WIDTH, "maxHeight": HEIGHT},
        )

    def _frame(self, event: dict[str, Any]) -> None:
        path = self.folder / f"{len(self.frames):06d}.jpg"
        path.write_bytes(base64.b64decode(event["data"]))
        self.frames.append((event["metadata"]["timestamp"], path))
        ack = self.cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})
        task = asyncio.ensure_future(ack)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def stop(self) -> Path:
        await self.cdp.send("Page.stopScreencast")
        end = time.time()
        times = [t for t, _ in self.frames] + [end]
        lines = ["ffconcat version 1.0"]
        for (t, path), after in zip(self.frames, times[1:], strict=True):
            lines += [f"file '{path.name}'", f"duration {max(after - t, 0.001):.4f}"]
        lines.append(f"file '{self.frames[-1][1].name}'")
        script = self.folder / "frames.txt"
        script.write_text("\n".join(lines))
        return script


async def tour(page: Page) -> None:
    async def say(text: str, seconds: float = 0) -> None:
        await page.evaluate("(t) => window.__caption(t)", text)
        await page.wait_for_timeout(seconds * 1000)

    async def click(target: Locator) -> None:
        await target.scroll_into_view_if_needed()
        # The first line of the text: the middle of a link on two lines can fall outside it.
        x, y = await target.evaluate(
            "(e) => { const r = e.getClientRects()[0]; return [r.x + r.width / 2, r.y + r.height / 2]; }"
        )
        await page.mouse.move(x, y, steps=22)
        await page.wait_for_timeout(180)
        await page.mouse.down()
        await page.mouse.up()

    async def section(name: str) -> None:
        await say("")
        await click(page.get_by_role("navigation").get_by_role("link", name=name, exact=True))

    async def experiment(name: str) -> None:
        await section("Experiments")
        await click(page.get_by_role("link", name=name, exact=True))
        await page.wait_for_url("**/experiments/*")
        await page.locator("main [role=tab]").first.wait_for()
        await page.wait_for_load_state("networkidle")

    async def scroll(to: int, seconds: float) -> None:
        await page.evaluate(SCROLL, [to, seconds * 1000])

    first, stress = (get(f"/api/experiments/{n}")["result"] for n in (1, 4))
    whole, held = (
        {k: v["value"] for k, v in first[side].items()} for side in ("metrics", "benchmark_metrics")
    )
    luck = stress["random_timing"]
    as_good = sum(v >= luck["strategy"] for v in luck["values"])

    await say("Quant Research Platform: a research lab that runs on your own computer", 3.6)

    await section("Market Data")
    await page.wait_for_load_state("networkidle")
    await say("Real prices: 28 years of EUR/USD from the European Central Bank", 1)
    await page.mouse.move(760, 420, steps=20)
    await page.mouse.move(1180, 470, steps=60)
    await page.wait_for_timeout(900)
    await click(page.get_by_role("tab", name="Quality"))
    await say("Every dataset is checked before it can be used", 2.6)

    await section("Research")
    await page.wait_for_load_state("networkidle")
    await say("The hypothesis and its five criteria were written before the study was run", 1.6)
    await scroll(420, 1.6)
    await page.wait_for_timeout(1300)

    await experiment("Declared parameters, whole period")
    await say(
        f"It looks good: {pct(whole['total_return'])} against {pct(held['total_return'])} for Buy and Hold",
        2.8,
    )
    await scroll(430, 1.4)
    await say("Every trade on the chart, executed on the day after its signal", 2.4)
    await scroll(1180, 1.6)
    await say(f"But it comes from only {whole['total_trades']:.0f} trades", 2.4)

    await experiment("Selection before 2016-01-01, test after")
    await say("The best parameters before 2016 are tested on the years after it", 3)
    await scroll(440, 1.4)
    await say("Good results in the first period did not carry over to the second", 3)

    await experiment("Parameters re-selected over time")
    await say("Walk-forward: choose on the past, judge on the next year, repeat", 1.6)
    await scroll(520, 1.4)
    await page.wait_for_timeout(1800)

    await experiment("Stress tests of the declared parameters")
    await scroll(380, 1.4)
    await say(
        f"{as_good} of {luck['draws']} strategies with random timing did at least as well", 3.6
    )

    await experiment("Eight currencies held by a euro investor")
    await say("Portfolios: four methods simulated over time, with costs", 1.4)
    await scroll(420, 1.4)
    await page.wait_for_timeout(1500)

    await experiment("Equal weights in four currencies")
    await say("Risk: VaR checked against history, contributions, scenarios and limits", 1.4)
    await scroll(420, 1.4)
    await page.wait_for_timeout(1500)

    await experiment("One year of the EUR/USD crossover")
    await say("Monte Carlo: four methods and their assumptions, side by side", 1.4)
    await scroll(420, 1.4)
    await page.wait_for_timeout(1500)

    await experiment("Direction of EUR/USD over five days")
    await say("Machine learning: compared with forecasts that need no learning", 1.4)
    await scroll(420, 1.4)
    await page.wait_for_timeout(1500)

    await experiment("Declared parameters, whole period")
    await say("Any saved result can be run again")
    await click(page.get_by_role("button", name="Reproduce"))
    await page.locator("text=Reproduced exactly").wait_for(timeout=30_000)
    await page.mouse.move(900, 330, steps=15)
    await say("The same data and configuration give exactly the same result", 3)

    await section("Reports")
    await page.wait_for_load_state("networkidle")
    await say("The study ends in a report: HTML, PDF, Excel or JSON", 2.2)
    report = get("/api/reports")[0]["id"]
    await page.goto(f"{URL}/api/reports/{report}/html")
    await page.wait_for_timeout(500)
    await say("The conclusion: 2 of 5 criteria hold. The hypothesis is not supported.", 4.5)
    await say("", 0.5)


async def record(folder: Path) -> Path:
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=CHROME, headless=True)
        context = await browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            color_scheme="dark",
            bypass_csp=True,
        )
        await context.add_init_script(OVERLAY)
        context.set_default_timeout(15_000)
        page = await context.new_page()
        await page.goto(URL)
        await page.wait_for_load_state("networkidle")
        await page.wait_for_timeout(1200)
        camera = Camera(await context.new_cdp_session(page), folder)
        await camera.start()
        await tour(page)
        script = await camera.stop()
        await browser.close()
    return script


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def encode(script: Path) -> None:
    video = OUT / "demo.mp4"
    ffmpeg(
        *("-f", "concat", "-safe", "0", "-i", str(script)),
        *("-vf", "fps=30,format=yuv420p"),
        *("-c:v", "libx264", "-preset", "slow", "-crf", "21", "-movflags", "+faststart"),
        str(video),
    )
    begin, end = GIF_SECONDS
    palette = (
        "split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=none"
    )
    ffmpeg(
        *("-ss", str(begin), "-t", str(end - begin), "-i", str(video)),
        *("-vf", f"fps=10,scale=1000:-1:flags=lanczos,{palette}:diff_mode=rectangle"),
        str(OUT / "demo.gif"),
    )


def main() -> int:
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg was not found")
    with tempfile.TemporaryDirectory(prefix="qrp-video-") as tmp, running_application():
        encode(asyncio.run(record(Path(tmp))))
    for name in ("demo.mp4", "demo.gif"):
        print(name, f"{(OUT / name).stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
