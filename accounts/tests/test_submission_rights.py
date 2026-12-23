import datetime
from unittest.mock import patch, MagicMock

from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.db.models import ProtectedError
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from accounts.models import DEQARProfile, get_allowed_agencies, get_submitting_agency
from agencies.models import Agency, AgencyProxy, SubmittingAgency
from institutions.models import Institution
from reports.models import Report
from submissionapi.models import SubmissionPackageLog

AGENCY_FIXTURES = [
    'country_qa_requirement_type', 'country', 'flag', 'agency_historical_field',
    'agency_activity_type', 'agency_focus', 'permission_type', 'eqar_decision_type',
    'agency_demo_01', 'agency_demo_02', 'association', 'submitting_agency_demo',
]
REPORT_FIXTURES = AGENCY_FIXTURES + [
    'identifier_resource', 'country_historical_field', 'language', 'qf_ehea_level',
    'report_decision', 'report_status', 'degree_outcome', 'institution_historical_field',
    'institution_demo_01', 'institution_demo_02', 'institution_demo_03',
    'users', 'report_demo_01',
]


class UsersMixin:
    """
    no_profile: no DEQARProfile; no_agency: profile without proxies; agency: may submit for agency 5 only
    """
    def create_users(self):
        self.no_profile = User.objects.create_user('no_profile', 'np@deqar.eu', 'x')
        self.no_agency = User.objects.create_user('no_agency', 'na@deqar.eu', 'x')
        self.agency = User.objects.create_user('agency', 'ag@deqar.eu', 'x')
        self.staff = User.objects.create_user('staff', 'st@deqar.eu', 'x', is_staff=True)
        empty = SubmittingAgency.objects.create(external_agency='No agency', external_agency_acronym='NoAgency')
        DEQARProfile.objects.create(user=self.no_agency, submitting_agency=empty)
        DEQARProfile.objects.create(user=self.agency, submitting_agency_id=2)   # GAC, proxy for agency 5
        DEQARProfile.objects.create(user=self.staff, submitting_agency=empty)

    def login(self, user):
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + Token.objects.get(user=user).key)


class AllowedAgenciesTest(UsersMixin, TestCase):
    fixtures = AGENCY_FIXTURES

    def setUp(self):
        self.create_users()

    def test_users(self):
        self.assertIsNone(get_submitting_agency(self.no_profile))
        self.assertFalse(get_allowed_agencies(self.no_profile).exists())
        self.assertFalse(get_allowed_agencies(self.no_agency).exists())
        self.assertEqual([a.id for a in get_allowed_agencies(self.agency)], [5])

    def test_proxy_dates(self):
        today = datetime.date.today()
        agency = Agency.objects.get(pk=5)
        for proxy_to, allowed in (
            (None, True),
            (today + datetime.timedelta(days=30), True),
            (today, True),
            (today - datetime.timedelta(days=1), False),
        ):
            with self.subTest(proxy_to=proxy_to):
                AgencyProxy.objects.filter(submitting_agency_id=2).update(proxy_to=proxy_to)
                self.assertEqual(SubmittingAgency.objects.get(pk=2).agency_allowed(agency), allowed)


class SubmissionRightsAPITest(UsersMixin, APITestCase):
    fixtures = REPORT_FIXTURES

    def setUp(self):
        self.create_users()

    def report_data(self, agency_id):
        report = Report.objects.filter(agency_id=5).first()
        return {
            'agency': agency_id,
            'activities': [report.agency_esg_activities.first().pk],
            'status': 1,
            'decision': 1,
            'institutions': [Institution.objects.first().pk],
            'valid_from': '2015-01-01',
            'report_files': [],
        }

    def test_reads_work_without_rights(self):
        for user in (self.no_profile, self.no_agency):
            self.login(user)
            with self.subTest(user=user.username):
                response = self.client.get('/auth/users/me/')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data['agencies'], [])
                response = self.client.get('/adminapi/v1/dashboard/badges/')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data['reports_total'], 0)
                response = self.client.get('/adminapi/v1/select/agency/')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.data), 0)
                institution = Institution.objects.first()
                self.assertEqual(self.client.get(f'/adminapi/v1/institutions/{institution.pk}/').status_code, 200)

    @patch('adminapi.views.agency_search_views.Searcher')
    def test_my_agencies_filter(self, searcher):
        searcher.return_value.search.return_value = MagicMock(hits=0, docs=[], facets={})
        for user, expected in ((self.no_profile, [{'id': 0}]), (self.no_agency, [{'id': 0}]), (self.agency, [{'id': 5}])):
            self.login(user)
            with self.subTest(user=user.username):
                self.assertEqual(self.client.get('/adminapi/v1/browse/my/agencies/').status_code, 200)
                self.assertEqual(searcher.return_value.initialize.call_args[0][0]['filters_or'], expected)

    @patch('adminapi.views.report_search_views.Searcher')
    def test_my_reports_without_profile(self, searcher):
        searcher.return_value.search.return_value = MagicMock(hits=0, docs=[], facets={})
        self.login(self.no_profile)
        self.assertEqual(self.client.get('/adminapi/v1/browse/my/reports/').status_code, 200)
        self.assertEqual(searcher.return_value.initialize.call_args[0][0]['filters_or'], [{'user_created': 'no_profile'}])

    def test_no_writes_without_rights(self):
        reports = Report.objects.count()
        for user in (self.no_profile, self.no_agency):
            self.login(user)
            for method, url in (
                ('post', '/submissionapi/v2/submit/report'),
                ('put', '/submissionapi/v2/submit/report'),
                ('post', '/submissionapi/v2/manage/report-file'),
                ('put', '/submissionapi/v2/manage/report-file'),
                ('delete', '/submissionapi/v2/manage/report-file'),
                ('delete', '/submissionapi/v2/delete/report/1/'),
                ('post', '/adminapi/v1/reports/'),
                ('put', '/adminapi/v1/reports/1/'),
                ('patch', '/adminapi/v1/my_agency/5/'),
            ):
                with self.subTest(user=user.username, url=url, method=method):
                    response = getattr(self.client, method)(url, {'agency': 5}, format='json')
                    self.assertEqual(response.status_code, 403, response.data)
            with self.subTest(user=user.username, url='csv'):
                response = self.client.post('/submissionapi/v2/submit/csv', 'agency\n5\n', content_type='text/csv')
                self.assertEqual(response.status_code, 403)
        self.assertEqual(Report.objects.count(), reports)
        self.assertEqual(SubmissionPackageLog.objects.count(), 0)

    def test_institutions_editable_by_staff_only(self):
        institution = Institution.objects.first()
        url = f'/adminapi/v1/institutions/{institution.pk}/'
        for user in (self.no_profile, self.no_agency, self.agency):
            self.login(user)
            for method in ('put', 'patch'):
                with self.subTest(user=user.username, method=method):
                    response = getattr(self.client, method)(url, {'website_link': 'http://changed.eu'}, format='json')
                    self.assertEqual(response.status_code, 403)
        self.login(self.staff)
        response = self.client.patch(url, {'website_link': 'http://changed.eu'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        institution.refresh_from_db()
        self.assertEqual(institution.website_link, 'http://changed.eu')

    def test_report_create_checks_agency(self):
        reports = Report.objects.count()
        for user, agency_id, status in (
            (self.agency, 5, 201),      # own agency
            (self.agency, 2, 403),      # someone else's
            (self.staff, 2, 201),       # staff: any agency
        ):
            self.login(user)
            with self.subTest(user=user.username, agency=agency_id):
                response = self.client.post('/adminapi/v1/reports/', self.report_data(agency_id), format='json')
                self.assertEqual(response.status_code, status, response.data)
        self.assertEqual(Report.objects.count(), reports + 2)

    def test_report_create_staff_without_profile(self):
        self.staff.deqarprofile.delete()
        reports = Report.objects.count()
        self.login(self.staff)
        response = self.client.post('/adminapi/v1/reports/', self.report_data(5), format='json')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Report.objects.count(), reports)

    def test_users_with_reports_are_protected(self):
        report = Report.objects.first()
        for field in ('created_by', 'updated_by'):
            with self.subTest(field=field):
                Report.objects.update(created_by=None, updated_by=None)
                Report.objects.filter(pk=report.pk).update(**{field: self.agency})
                with self.assertRaises(ProtectedError):
                    self.agency.delete()
        self.no_profile.delete()
        self.assertFalse(User.objects.filter(username='no_profile').exists())

    def test_submitting_agency_with_users_is_protected(self):
        with self.assertRaises(ProtectedError):
            SubmittingAgency.objects.get(pk=2).delete()


class RegistrationTest(APITestCase):
    def test_registration_closed(self):
        response = self.client.post('/auth/users/', {'username': 'new', 'password': 'Lkj34-sdfoiu'}, format='json')
        self.assertIn(response.status_code, (401, 403, 405))
        self.assertFalse(User.objects.filter(username='new').exists())

    # the URL is specific to each deployment and thus not included in the default settings
    @override_settings(DJOSER={
        **settings.DJOSER,
        'PASSWORD_RESET_CONFIRM_URL': 'https://admin.example.com/password-reset/{uid}/{token}',
    })
    def test_password_reset_still_works(self):
        User.objects.create_user('someone', 'someone@deqar.eu', 'x')
        response = self.client.post('/auth/users/reset_password/', {'email': 'someone@deqar.eu'}, format='json')
        self.assertEqual(response.status_code, 204)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('https://admin.example.com/password-reset/', mail.outbox[0].body)

    def test_set_password_still_works(self):
        user = User.objects.create_user('someone', 'someone@deqar.eu', 'old-Password-1')
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + Token.objects.get(user=user).key)
        response = self.client.post('/auth/users/set_password/',
                                    {'current_password': 'old-Password-1', 'new_password': 'Lkj34-sdfoiu'}, format='json')
        self.assertEqual(response.status_code, 204, response.data)


class UserAdminTest(TestCase):
    fixtures = AGENCY_FIXTURES

    def setUp(self):
        self.client.force_login(User.objects.create_superuser('admin', 'admin@deqar.eu', 'x'))

    def add_user(self, username, submitting_agency):
        return self.client.post(reverse('admin:auth_user_add', current_app='deqar_admin'), {
            'username': username, 'password1': 'Lkj34-sdfoiu', 'password2': 'Lkj34-sdfoiu',
            'deqarprofile-TOTAL_FORMS': '1', 'deqarprofile-INITIAL_FORMS': '0',
            'deqarprofile-0-submitting_agency': submitting_agency,
        })

    def test_profile_is_optional(self):
        self.assertEqual(self.add_user('reader', '').status_code, 302)
        self.assertEqual(self.add_user('submitter', '2').status_code, 302)
        self.assertFalse(DEQARProfile.objects.filter(user__username='reader').exists())
        self.assertEqual(DEQARProfile.objects.get(user__username='submitter').submitting_agency_id, 2)
        response = self.client.get(reverse('admin:auth_user_changelist', current_app='deqar_admin'))
        self.assertContains(response, '- none -')
        self.assertContains(response, 'GAC - German Accreditation Council')

    def test_help_text(self):
        response = self.client.get(reverse('admin:auth_user_add', current_app='deqar_admin'))
        self.assertContains(response, 'Leave empty for users without submission rights')
