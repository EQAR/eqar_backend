import datetime
import json
import os
import tempfile
from io import StringIO

from django.core.management import call_command, CommandError
from django.test import TestCase

from agencies.models import AgencyActivityGroup
from countries.models import Country, CountryInstitutionType, CountryQARequirementGroup, CountryQARequirement, \
    CountryQAARegulation, CountryIncomingTneRegulation


class CountryProfileCommandsTestCase(TestCase):
    fixtures = [
        'flag',
        'permission_type',
        'country',
        'agency_activity_type',
        'qf_ehea_level',
        'country_qa_lists',
    ]

    def setUp(self):
        self.country = Country.objects.get(iso_3166_alpha2='AT')
        self.country.general_note = '<p>General note with "quotes" & ümlauts</p>'
        self.country.lrc_signatory_date = datetime.date(1999, 3, 1)
        self.country.ehea_key_commitment_id = 3
        self.country.save()

        self.university = CountryInstitutionType.objects.create(
            country=self.country, name_national='Universität', name_english='University', eter_category_standard=1)
        self.fh = CountryInstitutionType.objects.create(
            country=self.country, name_national='Fachhochschule', name_english='University of applied sciences',
            eter_category_standard=2)
        self.activity = AgencyActivityGroup.objects.create(activity='Programme accreditation', activity_type_id=1)

        group = CountryQARequirementGroup.objects.create(
            country=self.country, combination_logic='OR', outgoing_tne_possible_id=1,
            outgoing_tne_conditions='<p>conditions</p>', mc_possible=True, mc_credit_limit=30)
        group.institution_types.set([self.university, self.fh])
        group.outgoing_tne_approval.set([1, 2])
        group.mc_qa.set([2])
        requirement = CountryQARequirement.objects.create(
            group=group, activity_group=self.activity, duration=72, fields_of_education=[
                'http://data.europa.eu/esco/isced-f/0611'], requirement_valid_from=datetime.date(2020, 1, 1),
            cbqa_possible_id=3, cbqa_criteria_id=1, cbqa_recognition_id=2, ea_possible_id=1)
        requirement.qf_ehea_levels.set([1, 2])
        requirement.cbqa_approval.set([1])
        CountryQAARegulation.objects.create(country=self.country, group=group, regulation='Group law',
                                            regulation_url='https://example.org/group',
                                            regulation_valid_from=datetime.date(2021, 1, 1))
        CountryQAARegulation.objects.create(country=self.country, regulation='General law',
                                            regulation_valid_from=datetime.date(2019, 1, 1))
        tne = CountryIncomingTneRegulation.objects.create(country=self.country, incoming_tne_possible_id=2,
                                                          incoming_tne_qa_id=1)
        tne.origin_groups.set([1, 3])
        tne.incoming_tne_approval.set([2])

        # another country's profile must not be affected
        self.other = Country.objects.get(iso_3166_alpha2='DE')
        other_group = CountryQARequirementGroup.objects.create(country=self.other)
        CountryQARequirement.objects.create(group=other_group, activity_group=self.activity)

    def export(self):
        out = StringIO()
        call_command('export_country_profiles', 'at', stdout=out)
        return json.loads(out.getvalue())

    def import_(self, data, *args):
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as f:
            json.dump(data, f)
        try:
            out = StringIO()
            call_command('import_country_profiles', f.name, *args, stdout=out)
            return out.getvalue()
        finally:
            os.unlink(f.name)

    def simulate_reset(self):
        """
        Replaces the profile as a database reset would: new institution type PKs, a default legacy group and changed
        country information.
        """
        self.country.qa_requirement_groups.all().delete()
        CountryQAARegulation.objects.filter(country=self.country).delete()
        self.country.incoming_tne_regulations.all().delete()
        CountryInstitutionType.objects.filter(country=self.country).delete()
        CountryInstitutionType.objects.create(country=self.country, name_national='Universität',
                                              name_english='University (ETER)')
        legacy = CountryQARequirementGroup.objects.create(country=self.country)
        CountryQARequirement.objects.create(group=legacy, qa_requirement_note='legacy')
        Country.objects.filter(pk=self.country.pk).update(general_note='old', lrc_signatory_date=None)

    def test_export_structure(self):
        data = self.export()
        profile = data['countries']['AT']
        self.assertEqual(profile['name_english'], 'Austria')
        self.assertNotIn('iso_3166_alpha2', profile['fields'])
        self.assertEqual(profile['fields']['lrc_signatory_date'], '1999-03-01')
        self.assertEqual(profile['groups'][0]['institution_types'], ['Fachhochschule', 'Universität'])
        self.assertEqual(profile['groups'][0]['requirements'][0]['qf_ehea_levels'], [1, 2])
        self.assertEqual(len(profile['groups'][0]['regulations']), 1)
        self.assertEqual(len(profile['regulations']), 1)
        self.assertEqual(data['references']['agencies.AgencyActivityGroup'],
                         {str(self.activity.pk): str(self.activity)})
        self.assertIn('lists.TneOriginGroup', data['references'])

    def test_round_trip(self):
        data = self.export()
        self.simulate_reset()
        out = self.import_(data)
        self.assertIn('created institution type "Fachhochschule"', out)

        self.assertEqual(self.export(), data | {'countries': {'AT': data['countries']['AT'] | {
            # existing institution types keep their values from ETER
            'institution_types': [t if t['name_national'] != 'Universität' else
                                  t | {'name_english': 'University (ETER)', 'eter_category_standard': None}
                                  for t in data['countries']['AT']['institution_types']],
        }}})
        self.assertFalse(CountryQARequirement.objects.filter(qa_requirement_note='legacy').exists())
        self.assertEqual(CountryQARequirement.objects.filter(group__country=self.other).count(), 1)

    def test_dry_run(self):
        data = self.export()
        self.simulate_reset()
        before = self.export()
        out = self.import_(data, '--dry-run')
        self.assertIn('[DRY RUN]', out)
        self.assertEqual(self.export(), before)

    def test_reference_mismatch_aborts(self):
        data = self.export()
        self.simulate_reset()
        before = self.export()
        self.activity.activity = 'Renamed'
        self.activity.save()
        with self.assertRaisesRegex(CommandError, 'AgencyActivityGroup'):
            self.import_(data)
        self.assertEqual(self.export(), before)

    def test_unknown_field_aborts(self):
        data = self.export()
        self.simulate_reset()
        before = self.export()
        data['countries']['AT']['groups'][0]['requirements'][0]['no_such_field'] = 1
        with self.assertRaisesRegex(CommandError, 'no_such_field'):
            self.import_(data)
        self.assertEqual(self.export(), before)

    def test_unknown_country_aborts(self):
        data = self.export()
        data['countries']['XX'] = data['countries'].pop('AT')
        with self.assertRaisesRegex(CommandError, 'Country XX'):
            self.import_(data)
