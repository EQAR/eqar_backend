import shutil
import tempfile
from unittest import mock

import requests
from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.test.utils import override_settings

from reports.models import Report, ReportFile
from submissionapi.downloaders.report_downloader import ReportDownloader, RetryHTTPError, WrongFileType
from submissionapi.tasks import download_file


@override_settings(
    CELERY_ALWAYS_EAGER=True,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    ADMINS=[('Admin', 'admin@example.com')],
)
class CeleryTaskTestCase(TestCase):
    fixtures = [
        'country_qa_requirement_type', 'country', 'qf_ehea_level', 'eqar_decision_type', 'language',
        'agency_activity_type', 'agency_focus', 'identifier_resource', 'flag', 'permission_type', 'degree_outcome',
        'agency_historical_field',
        'agency_demo_01', 'agency_demo_02', 'association',
        'submitting_agency_demo',
        'institution_historical_field',
        'institution_demo_01', 'institution_demo_02', 'institution_demo_03',
        'programme_demo_01', 'programme_demo_02', 'programme_demo_03',
        'programme_demo_04', 'programme_demo_05', 'programme_demo_06',
        'programme_demo_07', 'programme_demo_08', 'programme_demo_09',
        'programme_demo_10', 'programme_demo_11', 'programme_demo_12',
        'report_decision', 'report_status',
        'users', 'report_demo_01'
    ]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._temp_media_root = tempfile.mkdtemp(prefix='test_media_')
        cls._media_override = override_settings(MEDIA_ROOT=cls._temp_media_root)
        cls._media_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._media_override.disable()
        shutil.rmtree(cls._temp_media_root, ignore_errors=True)
        super().tearDownClass()

    def test_download_file(self):
        report = Report.objects.get(pk=1)
        result = download_file.apply(args=('https://education.github.com/git-cheat-sheet-education.pdf', 1, 'ACQUIN'))
        self.assertTrue(result.successful())
        rf = report.reportfile_set.first()
        saved_name = rf.file.name
        self.assertIn('git-cheat-sheet-education', saved_name, msg=f"Actual saved filename: {saved_name}")
        self.assertTrue(saved_name.endswith('.pdf'), msg=f"Actual saved filename: {saved_name}")
        self.assertEqual(rf.download_status, ReportFile.DOWNLOAD_STATUS_SUCCESS)

    def test_send_submission_email(self):
        pass

    def test_download_file_sends_email_on_failure(self):
        Report.objects.filter(pk=1).update(created_by=None, updated_by=None)
        result = download_file.apply(args=('https://backend.deqar.eu/URL/FOR/SURE/DOES/NOT/EXIST', 1, 'ACQUIN'))
        self.assertFalse(result.successful())
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        # report has no created_by/updated_by: falls back to admins
        self.assertEqual(email.to, ['admin@example.com'])
        self.assertEqual(email.cc, [])
        self.assertIn("could not be downloaded (report 1)", email.subject)
        self.assertIn("HTTP 404", email.body)
        self.assertIn("HTTPError", email.body)
        self.assertNotIn("Traceback", email.body)
        report = Report.objects.get(pk=1)
        rf = report.reportfile_set.first()
        self.assertEqual(rf.download_status, ReportFile.DOWNLOAD_STATUS_FAILED)

    @mock.patch.object(ReportDownloader, 'download', side_effect=WrongFileType)
    def test_download_failure_email_to_creator_admins_cc(self, _download):
        Report.objects.filter(pk=1).update(created_by=User.objects.get(pk=1))
        result = download_file.apply(args=('https://example.com/file.pdf', 1, 'ACQUIN'))
        self.assertFalse(result.successful())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['test@deqar.eu'])
        self.assertEqual(mail.outbox[0].cc, ['admin@example.com'])
        self.assertIn("did not return a PDF file", mail.outbox[0].body)

    @mock.patch.object(ReportDownloader, 'download', side_effect=WrongFileType)
    def test_download_failure_email_prefers_updated_by(self, _download):
        updater = User.objects.create_user(username='updater', email='updater@example.com')
        Report.objects.filter(pk=1).update(created_by=User.objects.get(pk=1), updated_by=updater)
        download_file.apply(args=('https://example.com/file.pdf', 1, 'ACQUIN'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['updater@example.com'])
        self.assertEqual(mail.outbox[0].cc, ['admin@example.com'])

    def test_download_failure_email_only_after_retries_exhausted(self):
        response = requests.Response()
        response.status_code = 503
        with mock.patch.object(ReportDownloader, 'download',
                               side_effect=RetryHTTPError(response=response)) as download:
            result = download_file.apply(args=('https://example.com/file.pdf', 1, 'ACQUIN'))
        self.assertFalse(result.successful())
        # all attempts were made, but only the final failure triggers an email
        self.assertEqual(download.call_count, download_file.max_retries + 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("HTTP 503", mail.outbox[0].body)
        rf = ReportFile.objects.get(pk=1)
        self.assertEqual(rf.download_status, ReportFile.DOWNLOAD_STATUS_FAILED)
