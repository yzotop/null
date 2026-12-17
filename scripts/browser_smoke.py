#!/usr/bin/env python3
"""Проверяет поиск, карту и график Бенфорда без запросов к CDN."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import Thread
import unittest

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class SiteSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = partial(QuietHandler, directory=ROOT)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.addClassCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)
        cls.base = f"http://127.0.0.1:{server.server_port}"

        playwright = cls.enterClassContext(sync_playwright())
        cls.browser = playwright.chromium.launch(
            executable_path=os.environ.get("SMOKE_CHROMIUM_EXECUTABLE")
        )
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        context.route(
            "**/*",
            lambda route: route.continue_()
            if route.request.url.startswith(f"{self.base}/")
            else route.abort(),
        )
        self.page = context.new_page()

    def test_search_opens_matching_essay(self):
        self.page.goto(f"{self.base}/find.html")
        expect(self.page.locator('#types button[data-t="all"]')).to_be_visible()
        self.page.locator("#q").fill("0.999")
        essay = "/essays/zero-point-nine.html"
        self.page.locator(f'#results a[href="{essay}"]').click()
        expect(self.page).to_have_url(f"{self.base}{essay}")
        expect(self.page).to_have_title("0.999… = 1 — null/essays")

    def test_map_draws_graph(self):
        graph = json.loads((ROOT / "data/links.json").read_text(encoding="utf-8"))
        self.assertTrue(graph["nodes"] and graph["edges"])
        self.page.goto(f"{self.base}/map.html")
        expect(self.page.locator("#graph g.node circle")).to_have_count(len(graph["nodes"]))
        expect(self.page.locator("#graph line")).to_have_count(len(graph["edges"]))

    def test_search_accepts_reordered_words_and_aliases(self):
        self.page.goto(f"{self.base}/find.html")
        expect(self.page.locator('#types button[data-t="all"]')).to_be_visible()
        self.page.locator("#q").fill("заключенного  дилемма")
        result = self.page.locator('#results a[data-id="pr-prisoners"]')
        expect(result.locator("mark")).to_have_text(["дилемма", "заключённого"])

        self.page.locator("#q").fill("цпт")
        expect(self.page.locator('#results a[data-id="es-clt"]')).to_be_visible()

    def test_map_restores_neighborhood_from_url(self):
        graph = json.loads((ROOT / "data/links.json").read_text(encoding="utf-8"))
        node = "es-zero-nine"
        neighbors = {node}
        edge_count = 0
        for edge in graph["edges"]:
            if node in (edge["from"], edge["to"]):
                neighbors.update((edge["from"], edge["to"]))
                edge_count += 1
        self.assertGreater(edge_count, 0)

        url = f"{self.base}/map.html?node={node}"
        self.page.goto(url)
        expect(self.page.locator("#map-focus")).to_have_value(node)
        expect(self.page.locator("#focus-page")).to_have_attribute(
            "href", "/essays/zero-point-nine.html"
        )
        visible = self.page.locator("#graph g.node:visible")
        expect(visible).to_have_count(len(neighbors))
        self.assertEqual(set(visible.evaluate_all("nodes => nodes.map(n => n.dataset.id)")), neighbors)
        expect(self.page.locator("#graph line:visible")).to_have_count(edge_count)

        self.page.locator("#map-focus").select_option("")
        expect(self.page).to_have_url(f"{self.base}/map.html")
        expect(visible).to_have_count(len(graph["nodes"]))
        self.page.go_back()
        expect(self.page).to_have_url(url)
        expect(visible).to_have_count(len(neighbors))

    def test_benford_switches_dataset(self):
        self.page.goto(f"{self.base}/visuals/benford.html")
        self.page.wait_for_function("Boolean(window.Chart?.getChart('benford'))")
        first_series = "() => Chart.getChart('benford').data.datasets[0].data"
        before = self.page.evaluate(first_series)
        self.assertTrue(before)
        self.page.get_by_role("button", name="фибоначчи").focus()
        self.page.keyboard.press("Tab")
        primes = self.page.get_by_role("button", name="простые", exact=True)
        expect(primes).to_be_focused()
        self.page.keyboard.press("Space")
        expect(primes).to_have_attribute("aria-pressed", "true")
        expect(self.page.locator("#dsName")).to_have_text("простые")
        expect(self.page.get_by_role("status")).to_contain_text("Набор «простые»")
        self.assertNotEqual(self.page.evaluate(first_series), before)

    def test_normal_distribution_has_keyboard_controls_and_summary(self):
        self.page.goto(f"{self.base}/visuals/normal-distribution.html")
        center = self.page.get_by_role("slider", name="среднее μ")
        center.focus()
        self.page.keyboard.press("ArrowRight")
        expect(center).to_have_value("0.1")
        expect(self.page.get_by_role("img", name="Плотность нормального распределения")
               ).to_have_accessible_description(
            "Пик кривой находится в точке 0.1. Около 68% значений лежат между -0.9 и 1.1."
        )

    def test_law_of_large_numbers_can_step_with_keyboard(self):
        self.page.goto(f"{self.base}/visuals/law-of-large-numbers.html")
        self.page.get_by_role("button", name="один бросок").press("Enter")
        expect(self.page.locator("#lln-summary")).to_contain_text("Бросков: 1.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
