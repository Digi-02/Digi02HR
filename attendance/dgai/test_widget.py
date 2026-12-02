import re

from django.contrib.auth.models import User
from django.contrib.staticfiles import finders
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from attendance.models import Category, DigiDocDocument, Employee, Organization, OrganizationMembership
from attendance.organization import ensure_default_categories

from .tests import API_SETTINGS


@override_settings(**API_SETTINGS)
class DgaiWidgetTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name="Digi AI Widget Test",
            slug="dgai-widget-test",
            setup_completed=True,
        )
        ensure_default_categories(self.organization)
        self.category = Category.objects.filter(
            organization=self.organization
        ).first()
        self.owner = self.make_member("owner", "widget-owner")

    def make_member(self, role, username):
        user = User.objects.create_user(username, password="widget-test-password")
        OrganizationMembership.objects.create(
            user=user,
            organization=self.organization,
            role=role,
            is_active=True,
        )
        if role in {"employee", "manager"}:
            profile = Employee.objects.create(
                organization=self.organization,
                user=user,
                employee_id=username.upper(),
                category=self.category,
                first_name="Widget",
                last_name="Employee",
                email=username + "@example.test",
                phone="0000000000",
                gender="MALE",
            )
            if role == "manager":
                Employee.objects.create(
                    organization=self.organization,
                    employee_id=username.upper()[:13] + "-REPORT",
                    category=self.category,
                    first_name="Direct",
                    last_name="Report",
                    email=username + "-report@example.test",
                    phone="0000000000",
                    gender="MALE",
                    line_manager=profile,
                )
        return user

    def page_for(self, user, path=None):
        client = Client()
        if user is not None:
            client.force_login(user)
        if path is None:
            path = reverse("dashboard")
        return client.get(path, follow=True)

    def assert_widget_present(self, response):
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")
        self.assertIn('id="dgaiWidget"', html)
        self.assertIn('id="dgaiWidgetPanel"', html)
        self.assertIn('aria-label="Digi AI"', html)
        self.assertIn("attendance/dgai-widget.js", html)
        self.assertNotIn("three-0.160.0.module.min.js", html)
        return html

    def assert_widget_absent(self, response):
        html = response.content.decode("utf-8")
        self.assertNotIn('id="dgaiWidget"', html)
        self.assertNotIn("attendance/dgai-widget.js", html)

    def test_owner_and_hr_admin_get_widget_on_common_pages(self):
        self.assert_widget_present(self.page_for(self.owner))
        hr_admin = self.make_member("hr_admin", "widget-hr-admin")
        self.assert_widget_present(self.page_for(hr_admin, reverse("employee_list")))
        self.assert_widget_present(self.page_for(self.owner, reverse("attendance_reports")))

    def test_disallowed_roles_and_anonymous_do_not_get_widget(self):
        role_pages = {
            "manager": reverse("dashboard"),
            "payroll_officer": reverse("finance_dashboard"),
            "employee": reverse("employee_self_service_dashboard"),
            "viewer": reverse("dashboard"),
        }
        for role, path in role_pages.items():
            with self.subTest(role=role):
                user = self.make_member(role, "widget-" + role)
                self.assert_widget_absent(self.page_for(user, path))

        self.assert_widget_absent(self.page_for(None))

    def test_disabled_or_unconfigured_feature_does_not_render_widget(self):
        with self.settings(DGAI_ENABLED=False):
            self.assert_widget_absent(self.page_for(self.owner))
        with self.settings(DGAI_API_KEY=""):
            self.assert_widget_absent(self.page_for(self.owner))

    def test_full_page_and_digidoc_editor_do_not_render_widget(self):
        full_page = self.page_for(self.owner, reverse("dgai_page"))
        self.assertEqual(full_page.status_code, 200)
        self.assert_widget_absent(full_page)

        document = DigiDocDocument.objects.create(
            organization=self.organization,
            created_by=self.owner,
            content_json={"type": "doc", "content": [{"type": "paragraph", "content": []}]},
        )
        editor = self.page_for(
            self.owner,
            reverse("digidoc_editor", args=[document.pk]),
        )
        self.assertEqual(editor.status_code, 200)
        self.assert_widget_absent(editor)

    def test_widget_scripts_are_external_static_assets_and_print_hidden(self):
        response = self.page_for(self.owner)
        html = self.assert_widget_present(response)
        for asset in (
            "attendance/dgai-markdown.js",
            "attendance/dgai-chat.js",
            "attendance/dgai-widget.js",
            "attendance/dgai-widget.css",
        ):
            self.assertTrue(finders.find(asset), asset)

        widget_start = html.index('id="dgaiWidget"')
        widget_end = html.index('id="shell-page-map"', widget_start)
        widget_markup = html[widget_start:widget_end]
        self.assertNotRegex(widget_markup, r"\son[a-z]+\s*=")
        self.assertIn("@media print", finders.find("attendance/dgai-widget.css") and open(
            finders.find("attendance/dgai-widget.css"),
            encoding="utf-8",
        ).read())

        template = open(
            "attendance/templates/attendance/base.html",
            encoding="utf-8",
        ).read()
        self.assertIn("attendance/dgai-widget.js", template)
        self.assertIn("attendance/dgai-widget.css", template)

    def test_quick_suggestions_and_history_are_shared_via_session_storage(self):
        chat_js = open(
            "attendance/static/attendance/dgai-chat.js",
            encoding="utf-8",
        ).read()
        for question in (
            "Who is late today?",
            "Who is on leave?",
            "Pending leave requests",
            "Today's attendance",
        ):
            self.assertIn(question, chat_js)
        self.assertIn("window.sessionStorage", chat_js)
        self.assertNotIn("localStorage", chat_js)
        self.assertIn("historyKeyPrefix", chat_js)
        self.assertIn("clearAllStoredHistory", chat_js)

        response = self.page_for(self.owner)
        html = response.content.decode("utf-8")
        self.assertIn('data-mode="widget"', html)
        self.assertIn('data-chat-url="/dgai/message/"', html)
        self.assertIn('data-confirm-url="/dgai/confirm/"', html)
        self.assertIn('data-cancel-url="/dgai/cancel/"', html)
