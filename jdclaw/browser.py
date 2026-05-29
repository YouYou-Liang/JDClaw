from typing import Iterable, List, Optional


class BrowserUnavailable(RuntimeError):
    pass


def extract_links_with_playwright(
    page_url: str,
    include_tokens: Iterable[str],
    limit: int,
    wait_ms: int = 3000,
) -> List[str]:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        raise BrowserUnavailable(
            "Playwright is not installed. Install with: python -m pip install -e '.[browser]'"
        ) from exc

    tokens = list(include_tokens)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(locale="zh-CN")
        page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(wait_ms)
        previous_count = -1
        stable_rounds = 0
        for _ in range(12):
            links = page.eval_on_selector_all(
                "a[href]",
                "(els) => els.map((a) => a.href).filter(Boolean)",
            )
            matched_count = len(_filter_links(links, tokens, limit))
            if matched_count >= limit:
                break
            stable_rounds = stable_rounds + 1 if matched_count == previous_count else 0
            if stable_rounds >= 3:
                break
            previous_count = matched_count
            page.mouse.wheel(0, 2400)
            page.wait_for_timeout(1200)
        links = page.eval_on_selector_all(
            "a[href]",
            "(els) => els.map((a) => a.href).filter(Boolean)",
        )
        browser.close()

    return _filter_links(links, tokens, limit)


def _filter_links(links: Iterable[str], tokens: List[str], limit: int) -> List[str]:
    out = []
    for link in links:
        if all(token in link for token in tokens) and link not in out:
            out.append(link)
        if len(out) >= limit:
            break
    return out


def extract_body_with_playwright(
    url: str,
    selectors: Iterable[str],
    wait_ms: int = 3000,
) -> Optional[str]:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        raise BrowserUnavailable(
            "Playwright is not installed. Install with: python -m pip install -e '.[browser]'"
        ) from exc

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(locale="zh-CN")
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(wait_ms)
        for selector in selectors:
            element = page.query_selector(selector)
            if element:
                html = element.evaluate("(el) => el.outerHTML")
                browser.close()
                return html
        html = page.evaluate("() => document.body ? document.body.outerHTML : ''")
        browser.close()
        return html or None
