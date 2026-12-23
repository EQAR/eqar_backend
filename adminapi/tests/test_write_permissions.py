from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from agencies.models import Agency, AgencyActivityGroup
from countries.models import Country


class ReferenceDataWritePermissionTest(APITestCase):
    """
    Only staff may change agencies, activity groups and countries - with any HTTP method
    """
    fixtures = [
        'country_qa_requirement_type', 'country', 'flag',
        'agency_historical_field',
        'agency_activity_type', 'agency_focus', 'permission_type',
        'eqar_decision_type',
        'agency_demo_01', 'agency_demo_02', 'association',
        'submitting_agency_demo'
    ]

    def setUp(self):
        self.user = User.objects.create_user(username='plain', password='x')
        self.staff = User.objects.create_user(username='staff', password='x', is_staff=True)
        self.group = AgencyActivityGroup.objects.first()
        self.targets = [
            ('/adminapi/v1/agencies/5/', Agency, 5, 'contact_person'),
            (f'/adminapi/v1/agencies/activity_group/{self.group.pk}/', AgencyActivityGroup, self.group.pk, 'activity'),
            ('/adminapi/v1/countries/64/', Country, 64, 'name_english'),
        ]

    def login(self, user):
        if user:
            self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + Token.objects.get(user=user).key)
        else:
            self.client.credentials()

    def test_non_staff_cannot_write(self):
        for user in (None, self.user):
            self.login(user)
            for url, model, pk, field in self.targets:
                for method in ('patch', 'put'):
                    with self.subTest(user=user, url=url, method=method):
                        before = getattr(model.objects.get(pk=pk), field)
                        response = getattr(self.client, method)(url, {field: 'CHANGED'}, format='json')
                        self.assertIn(response.status_code, (401, 403))
                        self.assertEqual(getattr(model.objects.get(pk=pk), field), before)

    def test_staff_can_patch(self):
        self.login(self.staff)
        for url, model, pk, field in self.targets:
            with self.subTest(url=url):
                response = self.client.patch(url, {field: 'CHANGED'}, format='json')
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(getattr(model.objects.get(pk=pk), field), 'CHANGED')

    def test_read_access_unchanged(self):
        self.login(None)
        self.assertEqual(self.client.get(self.targets[0][0]).status_code, 200)
        self.assertEqual(self.client.get(self.targets[1][0]).status_code, 200)
        self.assertIn(self.client.get(self.targets[2][0]).status_code, (401, 403))
        self.login(self.user)
        self.assertEqual(self.client.get(self.targets[2][0]).status_code, 200)
