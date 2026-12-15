import json
from unittest.mock import patch

from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from accounts.models import DEQARProfile
from agencies.models import SubmittingAgency, Agency
from reports.models import Report, ReportFile


class SubmissionAPIV2ReportTest(APITestCase):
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

    def setUp(self):
        self.valid_data = {
            "agency": "ACQUIN",
            "valid_from": "2010-05-05",
            "date_format": "%Y-%M-%d",
            "activities": [
                {
                    "id": "1"
                }
            ],
            "status": "1",
            "decision": "1",
            "institutions": [
                {
                    "eter_id": "DE0392",
                    "identifier": "LOCAL001",
                    "resource": "local identifier"
                }
            ],
            "programmes": [
                {
                    "name_primary": "Programme name",
                    "degree_outcome": "1",
                    "qf_ehea_level": "1"
                }
            ]
        }
        self.user = User.objects.create_user(username='testuser',
                                             email='testuser@eqar.eu',
                                             password='testpassword')
        self.user.save()
        self.token = Token.objects.get(user__username='testuser')
        submitting_agency = SubmittingAgency.objects.get(pk=1)
        self.deqar_profile = DEQARProfile.objects.create(user=self.user, submitting_agency=submitting_agency)
        self.deqar_profile.save()

    def test_one_report_submission_ok(self):
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.token.key)
        response = self.client.post(
            '/submissionapi/v2/submit/report',
            data=self.valid_data,
            format='json'
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['submission_status'], 'success')
        # add qualification
        self.valid_data["programmes"][0]["qualification_primary"] = "Bachelor of Science"
        response = self.client.post(
            '/submissionapi/v2/submit/report',
            data=self.valid_data,
            format='json'
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['submission_status'], 'success')
        # add alternative name
        self.valid_data["programmes"][0]["alternative_names"] = [
            {
                "name_alternative": "Another name",
                "qualification_alternative": "Bachelor der Wissenschaften",
            }
        ]
        response = self.client.post(
            '/submissionapi/v2/submit/report',
            data=self.valid_data,
            format='json'
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['submission_status'], 'success')
        # add more alternative names
        self.valid_data["programmes"][0]["alternative_names"].append(
            {
                "name_alternative": "Another name without qualification",
            }
        )
        response = self.client.post(
            '/submissionapi/v2/submit/report',
            data=self.valid_data,
            format='json'
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['submission_status'], 'success')


    def test_report_submission_post_vs_put(self):
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.token.key)
        data = self.valid_data.copy()
        data["local_identifier"] = "4711-echt-koelnisch-wasser"
        response = self.client.post(
            '/submissionapi/v2/submit/report',
            data=data,
            format='json'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['submission_status'], 'success')
        # same local ID with POST not allowed
        response = self.client.post(
            '/submissionapi/v2/submit/report',
            data=data,
            format='json'
        )
        self.assertEqual(response.status_code, 400)
        # same local ID with PUT is allowed
        response = self.client.put(
            '/submissionapi/v2/submit/report',
            data=data,
            format='json'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['submission_status'], 'success')
        # unknown local ID with PUT is not allowed
        data["local_identifier"] = "4711-echt-koelnisch-wasser-1948"
        response = self.client.put(
            '/submissionapi/v2/submit/report',
            data=data,
            format='json'
        )
        self.assertEqual(response.status_code, 400)

    @patch('submissionapi.flaggers.report_flagger.ReportFlagger.check_and_set_flags')
    def test_report_submission_rolls_back_on_mid_flow_error(self, mocked_check_and_set_flags):
        mocked_check_and_set_flags.side_effect = RuntimeError('Simulated failure after report populate')
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.token.key)
        reports_before = Report.objects.count()

        with self.assertRaises(RuntimeError):
            self.client.post(
                '/submissionapi/v2/submit/report',
                data=self.valid_data,
                format='json'
            )

        self.assertEqual(Report.objects.count(), reports_before)

    def test_report_submission_allows_valid_to_outside_activity_window_with_registration_fallback(self):
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.token.key)
        data = json.loads(json.dumps(self.valid_data))
        data['valid_to'] = '2022-01-01'

        response = self.client.post(
            '/submissionapi/v2/submit/report',
            data=data,
            format='json'
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['submission_status'], 'success')

    def test_report_submission_rejects_valid_from_outside_activity_window_with_activity_valid_to(self):
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.token.key)
        data = json.loads(json.dumps(self.valid_data))
        data['activities'] = [{'id': '5'}]
        data['valid_from'] = '2014-01-01'

        response = self.client.post(
            '/submissionapi/v2/submit/report',
            data=data,
            format='json'
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('activity #5', str(response.data))

    def _post_report_with_files(self, local_identifier, locations):
        data = json.loads(json.dumps(self.valid_data))
        data['local_identifier'] = local_identifier
        data['report_files'] = [
            {'original_location': loc, 'report_language': ['eng']} for loc in locations
        ]
        response = self.client.post('/submissionapi/v2/submit/report', data=data, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        report = Report.objects.get(pk=response.data['submitted_report']['id'])
        return data, report

    def test_report_update_keeps_and_updates_referenced_report_file(self):
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.token.key)
        data, report = self._post_report_with_files(
            'report-file-update-01',
            ['http://example.com/a.pdf', 'http://example.com/b.pdf']
        )
        file_a = report.reportfile_set.get(file_original_location='http://example.com/a.pdf')
        file_b = report.reportfile_set.get(file_original_location='http://example.com/b.pdf')

        data['report_files'] = [
            {
                'report_file_id': file_a.pk,
                'original_location': 'http://example.com/a-new.pdf',
                'display_name': 'Updated A',
                'report_language': ['eng']
            },
            {
                'original_location': 'http://example.com/c.pdf',
                'report_language': ['eng']
            }
        ]
        response = self.client.put('/submissionapi/v2/submit/report', data=data, format='json')
        self.assertEqual(response.status_code, 200, response.data)

        file_a.refresh_from_db()
        self.assertEqual(file_a.report_id, report.id)
        self.assertEqual(file_a.file_original_location, 'http://example.com/a-new.pdf')
        self.assertEqual(file_a.file_display_name, 'Updated A')
        self.assertFalse(ReportFile.objects.filter(pk=file_b.pk).exists())
        self.assertTrue(report.reportfile_set.filter(file_original_location='http://example.com/c.pdf').exists())
        self.assertEqual(report.reportfile_set.count(), 2)

    def test_report_update_rejects_report_file_of_other_report(self):
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.token.key)
        _, other_report = self._post_report_with_files(
            'report-file-update-other', ['http://example.com/other.pdf']
        )
        other_file = other_report.reportfile_set.get()
        data, report = self._post_report_with_files(
            'report-file-update-02', ['http://example.com/own.pdf']
        )

        data['report_files'] = [
            {
                'report_file_id': other_file.pk,
                'original_location': 'http://example.com/hijacked.pdf',
                'report_language': ['eng']
            }
        ]
        response = self.client.put('/submissionapi/v2/submit/report', data=data, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('does not belong to this report', str(response.data))

        other_file.refresh_from_db()
        self.assertEqual(other_file.report_id, other_report.id)
        self.assertEqual(other_file.file_original_location, 'http://example.com/other.pdf')
        self.assertEqual(report.reportfile_set.count(), 1)
