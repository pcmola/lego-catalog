"""README·블로그용 실행 화면을 다시 캡처한다.

먼저 서버를 켠 뒤 실행한다.
    python server.py
    python scripts/capture_screenshots.py

결과: docs/screenshots/*.png (가로 1440px)
"""
import sys
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/screenshots"
BASE = "http://127.0.0.1:4173"
MAX_HEIGHT = 1500  # 카드 3-4줄 정도까지만

SHOTS = [
    ("01-catalog.png", "/"),
    ("02-search-game.png", "/?q=" + quote("게임 관련 제품 알려줘")),
    ("03-search-excavator.png", "/?q=" + quote("포크레인")),
    ("05-search-train.png", "/?q=" + quote("기차")),
    ("04-detail.png", "/detail.html?set=21344-1"),
]


def wait_ready(page, detail):
    if detail:
        page.wait_for_selector("h1", timeout=30000)
    else:
        page.wait_for_selector(".set-card", timeout=60000)
        page.wait_for_function(
            "() => { const l = document.querySelector('#loadingState'); return !l || l.hidden; }",
            timeout=60000,
        )
    # 화면 아래쪽 카드는 지연 로딩이라, 캡처 범위 안의 이미지를 바로 불러오게 한다
    page.evaluate(
        f"""() => document.querySelectorAll('img').forEach(i => {{
            if (i.getBoundingClientRect().top < {MAX_HEIGHT}) i.loading = 'eager';
        }})"""
    )
    # 캡처 범위를 한 번 훑어 내려가 지연 로딩을 깨운 뒤 맨 위로 돌아온다
    page.mouse.wheel(0, MAX_HEIGHT)
    page.wait_for_timeout(800)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_load_state("networkidle")
    page.wait_for_function(
        f"""() => [...document.images]
            .filter(i => i.getBoundingClientRect().top < {MAX_HEIGHT})
            .every(i => i.complete && i.naturalWidth > 0)""",
        timeout=60000,
    )
    # 내려받은 사진을 화면에 다 그릴 때까지 (decoding="async" 대비)
    page.evaluate(
        f"""() => Promise.all([...document.images]
            .filter(i => i.getBoundingClientRect().top < {MAX_HEIGHT})
            .map(i => i.decode().catch(() => null)))"""
    )
    page.wait_for_timeout(500)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        for name, path in SHOTS:
            page.goto(BASE + path)
            detail = path.startswith("/detail")
            wait_ready(page, detail)
            if not detail:
                # 잡지 부록·폴리백이 앞을 차지하지 않게 '폴리백·페이퍼백·메탈박스 제외'를 켠다
                page.locator("label:has(#excludeBags)").click()
                page.wait_for_timeout(300)
                wait_ready(page, detail)
            height = min(page.evaluate("document.documentElement.scrollHeight"), MAX_HEIGHT)
            page.screenshot(path=str(OUT / name), clip={"x": 0, "y": 0, "width": 1440, "height": height},
                            full_page=True)
            print("저장:", OUT / name, height)
        browser.close()


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    main()
