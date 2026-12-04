"""Smoke test for the shared chrome (header/footer/announcement, from arxiv_brand).

Nothing else renders ``base/base.html``, so a chrome that fails to render would otherwise only
surface in a consuming app (auth/search) as a 500.
"""
from types import SimpleNamespace
from unittest import TestCase

from flask import Flask, render_template, render_template_string, request

from arxiv.base import Base, alerts, config as base_config
from arxiv.base.factory import create_web_app


class TestSpinoutChromeRenders(TestCase):
    """The spinout chrome renders without a BuildError."""

    def test_base_chrome_renders(self):
        """``base/base.html`` renders; every chrome ``url_for`` resolves."""
        app = create_web_app()
        app.config["SPINOUT_BANNER_ENABLED"] = True
        with app.test_request_context("/"):
            html = render_template("base/base.html", pagetitle="Test")
        # header + footer + (enabled) announcement banner are all present.
        self.assertIn("ds-site-header", html)
        self.assertIn("ds-site-footer", html)
        self.assertIn("ds-announcement", html)


class TestSharedChrome(TestCase):
    """The shared chrome keeps base's sign-in state and follows the app's hosts."""

    def render(self, app, user=""):
        with app.test_request_context("/"):
            if user:
                request.session = SimpleNamespace(user=SimpleNamespace(name=user))
            return render_template("base/base.html", pagetitle="Test")

    def test_signed_out_and_in(self):
        app = create_web_app()
        self.assertIn('href="https://arxiv.org/login" class="ds-site-header-login">Log in<', self.render(app))
        self.assertIn('href="https://arxiv.org/user" class="ds-site-header-login">Account<',
                      self.render(app, user="Ada"))   # Log out is on the account page

    def test_signed_in_on_request_auth(self):
        """arxiv.auth's Auth puts the session on ``request.auth``; the header follows it."""
        app = create_web_app()
        with app.test_request_context("/"):
            request.auth = SimpleNamespace(user=SimpleNamespace(name="Marvin"))
            html = render_template("base/base.html", pagetitle="Test")
        self.assertIn('href="https://arxiv.org/user" class="ds-site-header-login">Account<', html)

    def test_links_follow_the_apps_hosts(self):
        app = Flask("dev_host")
        app.config.from_object(base_config)
        app.config.update(BASE_SERVER="browse.dev.arxiv.org", AUTH_SERVER="auth.dev.arxiv.org",
                          HELP_SERVER="info.dev.arxiv.org",
                          BRAND_STATIC_BASE="https://static.dev.arxiv.org/static/design-system/latest/")
        Base(app)
        html = self.render(app)
        for part in ('href="https://browse.dev.arxiv.org/search"', 'href="https://auth.dev.arxiv.org/login"',
                     'href="https://info.dev.arxiv.org/help"',
                     'src="https://static.dev.arxiv.org/static/design-system/latest/chrome/banner.js"'):
            self.assertIn(part, html)


class TestDesignSystemPage(TestCase):
    """DS_PAGE: base's page shell as a design-system page; off, the page is unchanged."""

    def render(self, ds_page=None, template="base/base.html"):
        app = create_web_app()
        if ds_page is not None:
            app.config["DS_PAGE"] = ds_page
        with app.test_request_context("/"):
            alerts.flash_failure("The file failed to render.", title="Could not save")
            alerts.flash_info("Choosing the wrong category may delay announcement.",
                              dismissable=False)
            if template.startswith("{"):
                return render_template_string(template, pagetitle="Test")
            return render_template(template, pagetitle="Test")

    def test_off_by_default(self):
        """Guard: without DS_PAGE the shell keeps base's Bulma page and alerts."""
        html = self.render()
        for part in ("<body>\n", '<a href="#main-container" class="ds-skip-link">',
                     '<main class="container" id="main-container">',
                     'css/arxivstyle.css" />', "fontawesome-free-5.11.2-web/js/all.js",
                     '<div class="notifications" role="alert" aria-atomic="true">',
                     '<div class="notification is-danger">'):
            self.assertIn(part, html)
        self.assertNotIn("ds-page", html)
        self.assertNotIn("ds-alert", html)

    def test_on(self):
        """With DS_PAGE the body is a ds-page, main is the container, and no Bulma loads."""
        html = self.render(ds_page=True)
        for part in ('<body class="ds-page">', '<a href="#main" class="ds-skip-link">',
                     '<main class="ds-container" id="main">'):
            self.assertIn(part, html)
        for part in ("arxivstyle.css", "fontawesome", "main-container", 'class="notification'):
            self.assertNotIn(part, html)
        self.assertIn("js/notification.js", html)   # dismisses .ds-close.notification-dismiss

    def test_head_links_a_design_system_page(self):
        """The head links what a design-system page loads, in using.html's order: fonts.css,
        the stylesheet (the component rules, then the OS-following dark block) and theme.js,
        which is not deferred so the reader's theme is on <html> before the first paint."""
        html = self.render(ds_page=True)
        head = html[:html.index("</head>")]
        base = "https://static.arxiv.org/static/design-system/latest/"
        links = [f'<link rel="stylesheet" href="{base}fonts.css">',
                 f'<link rel="stylesheet" href="{base}design-system-components.css">',
                 f'<link rel="stylesheet" href="{base}design-system-os-dark.css">',
                 f'<script src="{base}theme.js"></script>']
        at = [head.find(link) for link in links]
        self.assertNotIn(-1, at, at)
        self.assertEqual(at, sorted(at))
        for name in ("fonts.css", "design-system-components.css"):
            self.assertEqual(head.count(name), 1, name)

    def test_header_has_the_theme_control(self):
        """The theme control and its live region sit in the header's tools region, after the
        navigation (design-system dark-mode.html, header.html)."""
        html = self.render(ds_page=True)
        header = html[html.index('<header class="ds-site-header'):html.index("</header>")]
        self.assertGreater(header.find('<div class="ds-site-header-tools">'),
                           header.index('<nav class="ds-site-header-nav"'))
        tools = header[header.index('<div class="ds-site-header-tools">'):]
        self.assertIn('<button type="button" class="ds-theme-toggle"></button>', tools)
        self.assertIn('<span id="ds-theme-status" class="is-sr-only" role="status"></span>', tools)

    def test_off_no_theme(self):
        """Guard: off, the page links no theme script, no dark stylesheet and no control."""
        html = self.render()
        for part in ("theme.js", "design-system-os-dark.css", "ds-theme-toggle", "ds-site-header-tools"):
            self.assertNotIn(part, html)

    def test_template_sets_it(self):
        """A template turns it on with ``{% set ds_page = true %}``; the head and header follow."""
        html = self.render(template='{% extends "base/base.html" %}{% set ds_page = true %}')
        self.assertIn('<body class="ds-page">', html)
        self.assertNotIn("arxivstyle.css", html)
        self.assertIn("theme.js", html)
        self.assertIn('class="ds-theme-toggle"', html)

    def test_alerts(self):
        """Alerts in the design system's markup: state class, icon, title, no role at load."""
        html = self.render(ds_page=True)
        main = html[html.index('<main class="ds-container" id="main">'):html.index("</main>")]
        self.assertIn('<div class="ds-alert ds-alert--error">', main)
        self.assertIn('<p class="ds-alert-title">Could not save</p>', main)
        self.assertIn('<p>The file failed to render.</p>', main)
        self.assertIn('<div class="ds-alert">', main)   # info is the container's own state
        self.assertEqual(main.count('class="ds-alert-icon"'), 2)
        self.assertIn('stroke-linecap="round"', main)
        self.assertNotIn("role=", main)
        # The dismissable one has a named close control that notification.js hides it with.
        self.assertEqual(main.count('<button type="button" class="ds-close notification-dismiss">'), 1)
        self.assertIn('<span class="is-sr-only">Dismiss this message</span>', main)

    def test_hidden_alerts_stay_hidden(self):
        """flash_hidden carries data to the next request, never a message: the Bulma macro's
        ``is-hidden`` class hid it, and the design system's alerts leave it out."""
        app = create_web_app()
        app.config["DS_PAGE"] = True
        with app.test_request_context("/"):
            alerts.flash_hidden({"identifier": "5", "files": []}, "_status")
            html = render_template("base/base.html", pagetitle="Test")
        main = html[html.index('<main class="ds-container" id="main">'):html.index("</main>")]
        self.assertNotIn("ds-alert", main)
        self.assertNotIn("_status", main)
        self.assertNotIn("identifier", main)
        with app.test_request_context("/"):
            alerts.flash_hidden({"identifier": "5"}, "_status")
            alerts.flash_success("Uploaded paper.tex.")
            html = render_template("base/base.html", pagetitle="Test")
        main = html[html.index('<main class="ds-container" id="main">'):html.index("</main>")]
        self.assertEqual(main.count('class="ds-alert-icon"'), 1)
        self.assertIn('<div class="ds-alert ds-alert--success">', main)
        self.assertNotIn("identifier", main)

    def test_error_page(self):
        """With DS_PAGE the error page's content is design-system markup too."""
        app = create_web_app()
        app.config["DS_PAGE"] = True
        html = app.test_client().get("/404").get_data(as_text=True)
        main = html[html.index('<main class="ds-container" id="main">'):html.index("</main>")]
        self.assertIn('<header class="ds-page-header">', main)
        self.assertIn("<h1>Not Found</h1>", main)
        self.assertIn('<a href="mailto:help@arxiv.org">help@arxiv.org</a>', main)
        for bulma in ("has-text-centered", "is-size-", "columns", "title"):
            self.assertNotIn(bulma, main)
