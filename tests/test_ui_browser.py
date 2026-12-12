"""End-to-end test of the web page in a real browser (Playwright + Chromium) against the real API on demo data.

Skipped automatically when Playwright or its browser is not installed:  pip install playwright && playwright install chromium
"""

import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:                                            # pragma: no cover
    sync_playwright = None

import uvicorn

from prm.service.allocate import ServiceContext
from prm.service.api import create_app
from prm.service.demo import make_demo_engine
from prm.service.info import load_info
from prm.service.tokens import TokenStore


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, app):
        self.port = free_port()
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                break
            time.sleep(0.05)
        return f"http://127.0.0.1:{self.port}"

    def __exit__(self, *exc):
        self.server.should_exit = True
        self.thread.join(timeout=5)


def make_app(**kw):
    kw.setdefault("rate_per_minute", 600)                      # many browser tests share one address
    return create_app(ServiceContext.from_config(make_demo_engine()), topics=load_info(), **kw)


def browser_available():
    if sync_playwright is None:
        return False
    try:
        with sync_playwright() as p:
            p.chromium.launch().close()
        return True
    except Exception:                                          # pragma: no cover
        return False


@unittest.skipUnless(browser_available(), "Playwright / Chromium not installed")
class TestBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()
        cls.srv = Server(make_app())
        cls.url = cls.srv.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.srv.__exit__(None, None, None)
        cls.browser.close()
        cls.pw.stop()

    def open(self, lang="en", url=None):
        ctx = self.browser.new_context(locale=lang, viewport={"width": 1100, "height": 900})
        ctx.add_init_script("try { sessionStorage.setItem('prm_expand', '1'); } catch (e) {}")      # open every details group
        page = ctx.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.goto(url or self.url)
        page.wait_for_selector("body[data-ready='1']")
        self.addCleanup(ctx.close)
        return page

    def answer_beginner(self, page, horizon="12", reaction="wait"):
        page.click("#start")
        page.check("#level-beginner")
        page.wait_for_selector("#q-horizon_years")
        page.fill("#q-horizon_years", horizon)
        page.check(f"input[name=loss_reaction][value={reaction}]")
        page.check("input[name=needs_money_within_3y][value=false]")
        for qid, val in (("income_stability", "stable"), ("emergency_fund", "gt6"), ("objective", "growth")):
            page.check(f"input[name={qid}][value={val}]")

    def test_landing_banners_modules_and_notice(self):
        page = self.open()
        self.assertIn("Educational project", page.inner_text("#edu-banner"))
        self.assertIn("DEMO DATA", page.inner_text("#demo-banner"))
        self.assertEqual(page.locator("#modules li").count(), 3)
        self.assertEqual(page.locator("#modules li.soon").count(), 2)
        self.assertEqual(page.locator("#modules li button.primary").count(), 1)       # only the allocation can be opened
        for i in range(3):                                                           # every module explains itself
            page.locator("#modules li button.info").nth(i).click()
            self.assertTrue(page.is_visible("#info-dialog"))
            self.assertGreaterEqual(page.locator("#info-body li").count(), 2)
            page.keyboard.press("Escape")
        page.click("#btn-notice")
        self.assertTrue(page.is_visible("#info-dialog"))
        self.assertIn("not investment advice", page.inner_text("#info-what"))
        page.click("#info-close")
        self.assertFalse(page.is_visible("#info-dialog"))
        self.assertEqual(self.errors, [])

    def test_beginner_flow_gives_a_complete_result(self):
        page = self.open()
        self.answer_beginner(page)
        page.click("#submit")
        page.wait_for_selector("#view-result:not([hidden]) #weights-total")
        self.assertEqual(page.inner_text("#weights-total"), "100.0%")
        self.assertGreaterEqual(page.locator("table.weights tbody tr").count(), 4)
        self.assertEqual(page.locator("#howto li").count(), 5)
        self.assertEqual(page.locator("table.limits tbody tr").count(), 6)
        self.assertIn("Educational project", page.inner_text("#result-notice"))
        self.assertIn("DEMO DATA", page.inner_text("#warnings"))
        self.assertIn("Balanced", page.inner_text("#profile-name"))
        self.assertEqual(self.errors, [])

    def test_empty_form_shows_errors_and_sends_nothing(self):
        page = self.open()
        sent = []
        page.on("request", lambda r: sent.append(r.url) if "/v1/allocate" in r.url else None)
        page.click("#start")
        page.check("#level-beginner")
        page.wait_for_selector("#q-horizon_years")
        page.click("#submit")
        self.assertEqual(page.locator(".q .error:not([hidden])").count(), 6)
        page.fill("#q-horizon_years", "99")
        page.click("#submit")
        self.assertIn("outside", page.inner_text("[data-q=horizon_years] .error"))
        self.assertEqual(sent, [])

    def test_info_buttons_show_pros_assumptions_cons(self):
        page = self.open()
        page.click("#start")
        page.check("#level-beginner")
        page.wait_for_selector("#q-horizon_years")
        page.click("[data-q=horizon_years] button.info")
        self.assertTrue(page.is_visible("#info-dialog"))
        for section in ("pros", "assumptions", "cons"):
            self.assertGreaterEqual(page.locator(f"#info-body .info-{section} li").count(), 1)
        page.keyboard.press("Escape")
        self.assertFalse(page.is_visible("#info-dialog"))
        page.click("#levels .level:first-child button.info")
        self.assertIn("Beginner", page.inner_text("#info-title"))

    def test_every_info_button_of_a_result_opens_a_topic(self):
        page = self.open()
        self.answer_beginner(page)
        page.click("#submit")
        page.wait_for_selector("#weights-total")
        n = page.locator("#view-result button.info").count()
        self.assertGreaterEqual(n, 30)
        for i in range(n):
            page.locator("#view-result button.info").nth(i).click()
            self.assertTrue(page.is_visible("#info-dialog"), f"button {i} opened nothing")
            self.assertTrue(page.inner_text("#info-what").strip(), f"button {i}: empty text")
            self.assertGreaterEqual(page.locator("#info-body li").count(), 2)
            page.keyboard.press("Escape")

    def test_every_heading_and_column_of_the_result_has_an_info_button(self):
        page = self.open()
        self.answer_beginner(page)
        page.click("#submit")
        page.wait_for_selector("#weights-total")
        for h2 in page.locator("#view-result h2:not(.plain)").all():
            self.assertGreaterEqual(h2.locator("button.info").count(), 1, h2.inner_text())
        self.assertGreaterEqual(page.locator("#view-result h2").count(), 6)
        plain_columns = {"Number", "Value", "Limit", "Rule", "Why", "Set by your answers", ""}
        for th in page.locator("#view-result th").all():
            if th.locator("button.info").count() == 0:
                self.assertIn(th.inner_text().strip(), plain_columns)
        for name in ("ISIN", "Class", "Bound", "Status"):
            self.assertGreaterEqual(page.locator(f"#view-result th:has-text('{name}') button.info").count(), 1, name)
        self.assertEqual(self.errors, [])

    def test_glossary_lists_every_topic_and_opens_from_every_page(self):
        page = self.open()
        topics = load_info()
        for where in ("landing", "form"):
            if where == "form":
                page.click("#start")
            page.click("#btn-glossary")
            page.wait_for_selector("#view-glossary:not([hidden]) .gloss-item")
            self.assertEqual(page.locator(".gloss-item").count(), len(topics))
            self.assertEqual(page.locator("#view-glossary .gloss").count(), 7)
            self.assertEqual(page.locator(".gloss-item").count(), page.locator(".gloss-item button.info").count())
            page.locator(".gloss-item[data-topic-id=var99_1d] button.info").click()
            self.assertIn("VaR", page.inner_text("#info-title"))
            page.keyboard.press("Escape")
            page.click("#gloss-home")
        page.click("#btn-glossary")
        page.click(".lang button[data-lang=it]")
        page.wait_for_selector("#h-glossary:has-text('Glossario')")
        self.assertEqual(self.errors, [])

    def test_language_switch_keeps_the_result_and_translates_it(self):
        page = self.open()
        self.answer_beginner(page)
        page.click("#submit")
        page.wait_for_selector("#weights-total")
        page.click(".lang button[data-lang=it]")
        page.wait_for_selector("#result-notice:has-text('didattico')")
        self.assertIn("bilanciato", page.inner_text("#profile-name"))
        self.assertIn("Come realizzarlo", page.inner_text("#view-result"))
        self.assertEqual(page.inner_text("#weights-total"), "100.0%")

    def test_italian_questionnaire_from_italian_browser(self):
        page = self.open("it")
        self.assertIn("didattico", page.inner_text("#edu-banner"))
        page.click("#start")
        page.check("#level-intermediate")
        page.wait_for_selector("#q-horizon_years")
        self.assertIn("Tra quanti anni", page.inner_text("[data-q=horizon_years]"))
        self.assertIn("perdita temporanea", page.inner_text("#questions"))

    def test_expert_flow_with_percentages(self):
        page = self.open()
        page.click("#start")
        page.check("#level-expert")
        page.wait_for_selector("#q-var99_1d_tolerance")
        page.fill("#q-horizon_years", "15")
        page.fill("#q-var99_1d_tolerance", "1.5")
        page.fill("#q-max_drawdown_tolerance", "25")
        page.check("input[name=needs_money_within_3y][value=false]")
        for qid, val in (("income_stability", "stable"), ("emergency_fund", "gt6"), ("objective", "growth")):
            page.check(f"input[name={qid}][value={val}]")
        page.check("input[name=past_loss_experience][value=held_calm]")
        page.click("#submit")
        page.wait_for_selector("#weights-total")
        self.assertIn("Custom", page.inner_text("#profile-name"))
        self.assertIn("VaR", page.inner_text("#view-result"))
        self.assertEqual(self.errors, [])

    def test_every_question_explains_itself_on_screen_at_every_level(self):
        page = self.open()
        page.click("#start")
        expected = {"beginner": 8, "intermediate": 9, "expert": 12}      # with the currency question and the (conditional) currency-risk question
        for level, n in expected.items():
            page.check(f"#level-{level}")
            page.wait_for_selector(f"#questions .q:nth-child({n})", state="attached")
            self.assertEqual(page.locator("#questions .q").count(), n)
            self.assertEqual(page.locator("#questions .why-ask").count(), n)          # visible, not hidden behind a click
            self.assertTrue(page.locator("[data-q=fx_hedge]").is_hidden())            # asked only when the currency is not EUR
            for box in page.locator("#questions .q:not([hidden]) .why-ask").all():
                self.assertTrue(box.is_visible())
                self.assertGreater(len(box.inner_text()), 60)
        self.assertEqual(page.locator("[data-q=fx_tolerance]").count(), 0)
        self.assertEqual(self.errors, [])

    def _result_for_beginner(self, page):
        self.answer_beginner(page)
        page.click("#submit")
        page.wait_for_selector("#explain")

    def test_final_explanation_follows_the_level_and_can_be_switched(self):
        page = self.open()
        self._result_for_beginner(page)
        self.assertEqual(page.get_attribute("#explain", "data-level"), "beginner")
        self.assertEqual(page.locator("#explain .step").count(), 8)
        small = len(page.inner_text("#explain"))
        self.assertEqual(page.locator("#explain math").count(), 0)
        page.click("[data-explain-level=expert]")
        page.wait_for_selector("#explain[data-level=expert]")
        self.assertGreaterEqual(page.locator("#explain math").count(), 10)          # the expert text carries real formulas
        self.assertIn("Spinu", page.inner_text("#explain"))
        self.assertGreater(len(page.inner_text("#explain")), small)
        self.assertEqual(page.get_attribute("[data-explain-level=expert]", "aria-pressed"), "true")
        self.assertIn("100.0%", page.inner_text("#weights-total"))                  # same result, only the text changed
        self.assertEqual(self.errors, [])

    def test_mathematics_can_be_shown_step_by_step_and_hidden(self):
        page = self.open()
        self._result_for_beginner(page)
        self.assertEqual(page.locator("#theory").count(), 0)                        # closed by default
        page.click("#theory-toggle")
        page.wait_for_selector("#theory .tstep")
        self.assertEqual(page.locator("#theory .tstep").count(), 12)
        self.assertGreaterEqual(page.locator("#theory .formula-block").count(), 30)
        self.assertGreaterEqual(page.locator("#theory .formula-block math").count(), 30)               # real MathML formulas, not plain text
        self.assertIn("teaching project", page.inner_text("#theory"))
        self.assertGreaterEqual(page.locator("[data-tstep=risk_budget] math").count(), 5)
        self.assertNotIn("\\frac", page.inner_text("#theory"))                                          # no raw LaTeX on the page
        self.assertNotIn("\\Sigma", page.inner_text("#theory"))
        self.assertGreaterEqual(page.locator("[data-tstep=portfolio_risk] .example math").count(), 1)       # the numbers of the result, with a real symbol
        self.assertNotIn("$", page.inner_text("[data-tstep=portfolio_risk] .example"))
        self.assertGreaterEqual(page.locator("#theory button.info").count(), 1)
        page.click("#theory-toggle")
        page.wait_for_selector("#theory", state="detached")
        self.assertEqual(self.errors, [])

    def test_mathematics_is_in_italian_when_the_language_is_switched(self):
        page = self.open("it")
        self._result_for_beginner(page)
        page.click("#theory-toggle")
        page.wait_for_selector("#theory .tstep")
        self.assertIn("progetto didattico", page.inner_text("#theory"))
        self.assertIn("Rendimenti e valuta", page.inner_text("[data-tstep=returns] h4"))

    def test_outside_limits_come_with_a_reason(self):
        page = self.open()
        self._result_for_beginner(page)
        outside = page.locator("table.limits .badge.out").count() + page.locator("table.limits .badge.watch").count()
        notes = page.locator("#limit-notes li").count()
        self.assertGreaterEqual(outside, 1)                                          # the demo data always leave something outside
        self.assertEqual(notes, outside)                                             # one reason per limit that is not OK
        for li in page.locator("#limit-notes li").all():
            self.assertGreater(len(li.inner_text()), 80)
        self.assertGreaterEqual(page.locator("#limit-notes button.info").count(), 1)
        self.assertEqual(self.errors, [])

    def test_explanation_says_best_is_relative_and_switches_language(self):
        page = self.open()
        self._result_for_beginner(page)
        self.assertIn("no portfolio that is best for everyone", page.inner_text("[data-step=best]"))
        page.click(".lang button[data-lang=it]")
        page.wait_for_selector("#explain h2:has-text('Come è stato costruito')")
        self.assertIn("Non esiste un portafoglio migliore per tutti", page.inner_text("[data-step=best]"))
        self.assertEqual(page.locator("#explain h2 button.info").count(), 1)
        self.assertEqual(self.errors, [])

    def test_portfolio_check_and_method_comparison(self):
        page = self.open()
        self.answer_beginner(page)
        page.check("#pmode-have")
        page.wait_for_selector("#holding-rows select")
        page.click("#submit")                                                        # empty holdings: error, nothing sent
        self.assertFalse(page.is_hidden("#holdings-error"))
        values = page.eval_on_selector_all("#holding-rows select option", "o => o.map(x => x.value).filter(Boolean)")
        for i, amount in enumerate(("60000", "30000", "10000")):
            if i:
                page.click("#add-holding")
            page.locator("#holding-rows select").nth(i).select_option(values[i])
            page.locator("#holding-rows .h-amount").nth(i).fill(amount)
        page.fill("#new-cash", "5000")
        page.click("#submit")
        page.wait_for_selector("#check")
        self.assertGreaterEqual(page.locator("#check table tr").count(), 8)
        self.assertGreaterEqual(page.locator("#check [data-action]").count(), 3)
        self.assertIn("100 000", page.inner_text("#check"))
        self.assertEqual(page.locator("table.compare-table").count(), 0)
        page.click("#compare-toggle")
        page.wait_for_selector("table.compare-table")
        self.assertEqual(page.locator("table.compare-table tbody tr").count(), 7)
        self.assertEqual(page.locator("[data-method]").count(), 6)
        self.assertIn("in-sample", page.inner_text("#compare").lower())
        self.assertIn("#check", page.evaluate("() => '#' + document.getElementById('check').id"))   # the check survived the toggle
        page.click("#compare-toggle")
        page.wait_for_selector("table.compare-table", state="detached")
        self.assertEqual(self.errors, [])

    def test_limit_basis_currency_and_method_choice(self):
        page = self.open()
        self.answer_beginner(page)
        page.click("#submit")
        page.wait_for_selector("#limit-basis")
        rows = page.locator("#limit-basis tbody tr")
        self.assertEqual(rows.count(), 6)                                          # EUR: six limits, each with rule, reason and driver
        for i in range(rows.count()):
            self.assertEqual(rows.nth(i).locator("td").count(), 5)
            self.assertGreater(len(rows.nth(i).locator("td").nth(2).inner_text()), 10)
        self.assertIn("EUR", page.inner_text("#view-result"))
        page.click("#compare-toggle")
        page.wait_for_selector("table.compare-table")
        before = page.inner_text("#view-result")
        page.locator("[data-use-method='equal_weight']").click()
        page.wait_for_selector("tr.model td:has-text('Equal weight')")      # the starred row moved to the chosen method
        self.assertNotEqual(before, page.inner_text("#view-result"))
        self.assertEqual(page.input_value("#method"), "equal_weight")
        self.assertEqual(self.errors, [])

    def test_currency_question_defaults_to_eur_and_the_hedge_question_appears_only_for_other_currencies(self):
        page = self.open()
        self.answer_beginner(page)
        self.assertTrue(page.is_checked("input[name=base_currency][value=eur]"))             # default: EUR
        self.assertTrue(page.locator("[data-q=fx_hedge]").is_hidden())
        page.check("input[name=base_currency][value=pln]")
        self.assertTrue(page.locator("[data-q=fx_hedge]").is_visible())
        self.assertTrue(page.is_checked("input[name=fx_hedge][value=keep]"))
        page.check("input[name=base_currency][value=eur]")
        self.assertTrue(page.locator("[data-q=fx_hedge]").is_hidden())

    def test_pln_with_and_without_the_currency_hedge(self):
        page = self.open()
        self.answer_beginner(page)
        page.check("input[name=base_currency][value=pln]")
        page.click("#submit")
        page.wait_for_selector("#weights-total")
        self.assertIn("PLN", page.inner_text("#view-result"))
        self.assertGreaterEqual(page.locator("tr[data-basis=fx_share]").count(), 1)            # the currency limit is there
        self.assertNotIn("hedge", page.inner_text("#warnings").lower())
        page.click("#back")
        page.check("input[name=fx_hedge][value=remove]")
        page.click("#submit")
        page.wait_for_selector("#warnings:has-text('hedge')")
        self.assertIn("model, not a product", page.inner_text("#warnings"))
        self.assertEqual(self.errors, [])

    def test_numbers_are_in_eur_by_default_and_have_no_currency_limit(self):
        page = self.open()
        self.answer_beginner(page)
        page.click("#submit")
        page.wait_for_selector("#limit-basis")
        self.assertEqual(page.locator("#limit-basis tbody tr").count(), 6)
        self.assertEqual(page.locator("tr[data-basis=fx_share]").count(), 0)
        text = page.inner_text("#view-result")
        self.assertIn("EUR", text)
        self.assertNotIn("EUR/PLN", text)
        self.assertEqual(self.errors, [])

    def test_service_down_shows_a_message(self):
        page = self.open()
        self.answer_beginner(page)
        page.route("**/v1/allocate", lambda route: route.abort())
        page.click("#submit")
        page.wait_for_selector("#form-error:not([hidden])")
        self.assertIn("not reachable", page.inner_text("#form-error"))


@unittest.skipUnless(browser_available(), "Playwright / Chromium not installed")
class TestBrowserSimpleAnswerAndBacktest(unittest.TestCase):
    """No expand flag here: this is what a first-time visitor sees."""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()
        cls.srv = Server(make_app())
        cls.url = cls.srv.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.srv.__exit__(None, None, None)
        cls.browser.close()
        cls.pw.stop()

    def result_page(self, lang="en"):
        ctx = self.browser.new_context(locale=lang, viewport={"width": 1100, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.goto(self.url)
        page.wait_for_selector("body[data-ready='1']")
        page.click("#start")
        page.check("#level-beginner")
        page.wait_for_selector("#q-horizon_years")
        page.fill("#q-horizon_years", "12")
        page.check("input[name=loss_reaction][value=wait]")
        page.check("input[name=needs_money_within_3y][value=false]")
        for qid, val in (("income_stability", "stable"), ("emergency_fund", "gt6"), ("objective", "growth")):
            page.check(f"input[name={qid}][value={val}]")
        page.click("#submit")
        page.wait_for_selector("#simple")
        return page

    def test_first_screen_is_short_and_details_are_closed(self):
        page = self.result_page()
        self.assertTrue(page.is_visible("#simple-text"))
        self.assertTrue(page.is_visible("#simple .splitbar"))
        self.assertTrue(page.is_visible("#simple .pairs"))
        self.assertFalse(page.is_visible("#weights-total"))                       # the full table is behind a section
        self.assertFalse(page.is_visible("#limit-notes"))
        page.click("#g-numbers > summary")
        self.assertTrue(page.is_visible("#weights-total"))
        page.click("#expand-all")
        self.assertTrue(page.is_visible("#explain"))
        self.assertEqual(self.errors, [])

    def test_backtest_section_has_charts_and_the_reasons(self):
        page = self.result_page()
        page.wait_for_selector("#bt-simple")
        self.assertEqual(page.locator("#backtest svg.chart").count(), 3)
        self.assertGreaterEqual(page.locator("#backtest path.ln").count(), 6)
        self.assertEqual(page.locator("#bt-why li").count(), 4)
        self.assertIn("not chosen because it won", page.inner_text("#bt-why"))
        self.assertTrue(page.locator("#backtest").get_by_text("DEMO").count() or page.locator("#backtest .warn-inline").count())
        page.hover("#backtest svg.chart >> nth=0")                                 # the readout follows the pointer
        box = page.locator("#backtest svg.chart >> nth=0").bounding_box()
        page.mouse.move(box["x"] + box["width"] * 0.6, box["y"] + box["height"] * 0.5)
        page.wait_for_selector("#backtest .readout:has-text('20')")
        self.assertEqual(self.errors, [])

    def test_backtest_in_italian_and_follows_the_language_switch(self):
        page = self.result_page("it")
        page.wait_for_selector("#bt-simple:has-text('anni')")
        page.click("button[data-lang=en]")
        page.wait_for_selector("#bt-simple:has-text('years')")

    def test_no_stray_null_the_comparison_opens_by_itself_and_the_explanation_has_real_formulas(self):
        page = self.result_page()                                             # groups closed, as a first-time visitor sees them
        self.assertNotIn("null", page.inner_text("#view-result").split("Open all details")[0].lower().replace("nullable", ""))
        self.assertEqual(page.locator("#view-result > :text-is('null')").count(), 0)
        self.assertEqual(page.locator("table.compare-table").count(), 0)
        page.click("#g-compare > summary")                                    # opening the group starts the comparison: no second button needed
        page.wait_for_selector("table.compare-table")
        self.assertEqual(page.locator("table.compare-table tbody tr").count(), 6)
        page.click("#g-build > summary")
        page.click("[data-explain-level=expert]")
        page.wait_for_selector("#explain[data-level=expert]")
        page.click("#g-build > summary") if not page.is_visible("#explain") else None
        text = page.inner_text("#explain")
        for plain in ("w' S w", "sigma_p", "sqrt(", "sum_i", "w_i (S w)_i"):
            self.assertNotIn(plain, text)
        self.assertNotIn("$", text)
        self.assertGreaterEqual(page.locator("#explain math").count(), 10)
        self.assertEqual(self.errors, [])

    def test_info_dialog_and_questionnaire_formulas_are_real_mathematics(self):
        page = self.result_page()
        page.click("#g-numbers > summary")
        page.click("#g-compare > summary")
        page.wait_for_selector("table.compare-table")
        page.click("th button.info[data-topic=turnover]")
        page.wait_for_selector("#info-dialog[open]")
        self.assertGreaterEqual(page.locator("#info-what math").count(), 1)
        self.assertNotIn("$", page.inner_text("#info-what"))
        self.assertEqual(self.errors, [])

    def test_formulas_are_real_mathematics_not_text(self):
        page = self.result_page()
        page.click("#expand-all")
        page.click("#compare-toggle")
        page.wait_for_selector("table.compare-table")
        self.assertGreaterEqual(page.locator(".mstep math").count(), 6)
        self.assertNotIn("\\top", page.inner_text("#compare"))
        self.assertNotIn("$", page.inner_text("#compare"))
        self.assertEqual(self.errors, [])


class _Outbox:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, body):
        self.sent.append((to, subject, body))


@unittest.skipUnless(browser_available(), "Playwright / Chromium not installed")
class TestBrowserRealDataRequest(unittest.TestCase):
    def app(self, outbox, real=True):
        import dataclasses
        from prm.service.access import AccessManager
        demo = make_demo_engine()
        real_ctx = ServiceContext.from_config(dataclasses.replace(demo, is_demo=False)) if real else None
        access = AccessManager("a-long-random-secret-for-tests-only", "owner@example.com", "http://site.test", outbox)
        return create_app(ServiceContext.from_config(demo), topics=load_info(), access=access, real_ctx=real_ctx, contact_email="owner@example.com")

    def test_popup_request_then_token_unlocks_real_data_with_no_other_app_opened(self):
        import re
        out = _Outbox()
        with Server(self.app(out)) as url, sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page()
            popups = []
            page.on("popup", lambda x: popups.append(x))
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_selector("#ask-open:not([hidden])")
            page.click("#ask-open")
            page.wait_for_selector("#ask-dialog[open]")
            page.fill("#ask-email", "ada@example.com")
            page.fill("#ask-why", "short")
            page.click("#ask-send")
            self.assertTrue(page.is_visible("#ask-error"))                      # too short: nothing sent
            self.assertEqual(out.sent, [])
            page.fill("#ask-why", "I am a risk analyst and want to test the method on real prices.")
            page.click("#ask-send")
            page.wait_for_selector("#ask-done:not([hidden])")
            self.assertEqual(len(out.sent), 1)
            self.assertEqual(out.sent[0][0], "owner@example.com")
            self.assertIn("risk analyst", out.sent[0][2])
            # the author opens the link from his email and presses the button (second tab, plain HTML page)
            link = re.search(r"http://site\.test(/v1/access/approve\?\S+)", out.sent[0][2]).group(1)
            owner = b.new_page()
            owner.goto(url + link)
            owner.click("button")
            owner.wait_for_selector("text=Approved")
            self.assertEqual(out.sent[1][0], "ada@example.com")
            token = re.search(r"prm1\.\S+", out.sent[1][2]).group(0)
            # the visitor pastes the token on the site
            page.click("#ask-cancel")
            page.fill("#token", "wrong")
            page.click("#token-unlock")
            page.wait_for_selector("#access-status:has-text('not valid')")
            self.assertEqual(page.is_visible("#token-clear"), False)
            page.fill("#token", token)
            page.click("#token-unlock")
            page.wait_for_selector("#token-clear:not([hidden])")
            self.assertIn("Real data active until", page.inner_text("#access-status"))
            self.assertTrue(page.is_hidden("#demo-banner"))
            self.assertEqual(popups, [])
            self.assertEqual(errors, [])
            page.click("#token-clear")
            page.wait_for_selector("#ask-open:not([hidden])")
            self.assertTrue(page.is_visible("#demo-banner"))
            b.close()

    def test_without_access_configured_the_buttons_are_absent_and_the_author_is_to_be_contacted(self):
        with Server(make_app()) as url, sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page()
            page.goto(url)
            page.wait_for_selector("body[data-ready='1']")
            self.assertFalse(page.is_visible("#ask-open"))
            self.assertIn("contact the author", page.inner_text("#access-real"))
            b.close()


@unittest.skipUnless(browser_available(), "Playwright / Chromium not installed")
class TestBrowserInvitationOnly(unittest.TestCase):
    def test_token_is_required_and_works(self):
        tmp = Path(tempfile.mkdtemp())
        store = TokenStore(tmp / "t.json")
        good = store.create("student@example.com", 30)
        with Server(make_app(tokens=store, require_token=True, contact_email="author@example.com")) as url, sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page()
            page.goto(url)
            page.wait_for_selector("body[data-ready='1']")
            self.assertTrue(page.is_visible("#token"))
            self.assertIn("author@example.com", page.inner_text("#access-text"))
            page.click("#start")
            page.check("#level-beginner")
            page.wait_for_selector("#q-horizon_years")
            page.fill("#q-horizon_years", "12")
            page.check("input[name=loss_reaction][value=wait]")
            page.check("input[name=needs_money_within_3y][value=false]")
            for qid, val in (("income_stability", "stable"), ("emergency_fund", "gt6"), ("objective", "growth")):
                page.check(f"input[name={qid}][value={val}]")
            page.click("#submit")
            page.wait_for_selector("#form-error:not([hidden])")
            self.assertIn("invitation", page.inner_text("#form-error"))
            page.evaluate(f"document.getElementById('token').value = '{good}'")
            page.click("#submit")
            page.wait_for_selector("#simple")
            page.click("#expand-all")
            page.wait_for_selector("#weights-total")
            b.close()


if __name__ == "__main__":
    unittest.main()
