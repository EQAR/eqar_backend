"""
Export and import of country profiles (QA requirements, regulations, TNE rules and country-level QA information)
as JSON, independent of the primary keys of the records involved, e.g. to carry profiles over to a database reset
to a newer copy.

Countries are identified by their ISO 3166 alpha-2 code and institution types by their national name. QA
requirement groups, requirements and regulations are re-created on import. All other related records (controlled
lists, ESG activity groups) are referenced by primary key; the export records their labels, so that the import can
check that the target database has the same entries.
"""
import datetime

from django.apps import apps
from django.core.management import CommandError

from countries.models import Country, CountryInstitutionType, CountryQARequirementGroup, CountryQARequirement, \
    CountryQAARegulation, CountryIncomingTneRegulation

FORMAT_VERSION = 1

# identifiers and audit fields are not part of the profile
COUNTRY_EXCLUDE = {
    'id', 'parent', 'name_english', 'iso_3166_alpha2', 'iso_3166_alpha3', 'orgreg_subcountry_label',
    'orgreg_eu_2_letter_code', 'eu_controlled_vocab_country', 'eu_controlled_vocab_atu', 'generic_url',
    'created_at', 'created_by',
}
INSTITUTION_TYPE_EXCLUDE = {'id', 'country', 'created_at', 'updated_at'}
GROUP_EXCLUDE = {'id', 'country', 'institution_types'}
REQUIREMENT_EXCLUDE = {'id', 'group'}
REGULATION_EXCLUDE = {'id', 'country', 'group'}
INCOMING_TNE_EXCLUDE = {'id', 'country'}


def _fields(model, exclude):
    concrete = [f for f in model._meta.concrete_fields if f.name not in exclude]
    many_to_many = [f for f in model._meta.many_to_many if f.name not in exclude]
    return concrete, many_to_many


def _json_value(value):
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    return value


class ProfileExporter:

    def __init__(self):
        self.references = {}

    def _reference(self, model, obj):
        self.references.setdefault(model._meta.label, {})[str(obj.pk)] = str(obj)

    def dump(self, obj, exclude):
        """
        Returns the fields of a record as a dict; foreign keys and many-to-many fields as primary keys.
        """
        concrete, many_to_many = _fields(type(obj), exclude)
        data = {}
        for field in concrete:
            value = getattr(obj, field.attname)
            if field.is_relation and value is not None:
                self._reference(field.related_model, getattr(obj, field.name))
            data[field.attname] = _json_value(value)
        for field in many_to_many:
            related = list(getattr(obj, field.name).order_by('pk'))
            for related_obj in related:
                self._reference(field.related_model, related_obj)
            data[field.name] = [related_obj.pk for related_obj in related]
        return data

    def export_country(self, country):
        groups = []
        for group in country.qa_requirement_groups.order_by('id'):
            groups.append({
                'fields': self.dump(group, GROUP_EXCLUDE),
                'institution_types': [t.name_national for t in group.institution_types.order_by('name_national')],
                'requirements': [self.dump(r, REQUIREMENT_EXCLUDE) for r in group.requirements.order_by('id')],
                'regulations': [self.dump(r, REGULATION_EXCLUDE) for r in group.regulations.order_by('id')],
            })
        return {
            'name_english': country.name_english,
            'fields': self.dump(country, COUNTRY_EXCLUDE),
            'institution_types': [self.dump(t, INSTITUTION_TYPE_EXCLUDE)
                                  for t in country.institution_types.order_by('name_national')],
            'groups': groups,
            'regulations': [self.dump(r, REGULATION_EXCLUDE)
                            for r in CountryQAARegulation.objects.filter(country=country, group__isnull=True)
                            .order_by('id')],
            'incoming_tne_regulations': [self.dump(r, INCOMING_TNE_EXCLUDE)
                                         for r in country.incoming_tne_regulations.order_by('id')],
        }

    def export(self, countries):
        exported = {country.iso_3166_alpha2: self.export_country(country) for country in countries}
        return {
            'format': FORMAT_VERSION,
            'references': {label: dict(sorted(items.items(), key=lambda item: int(item[0])))
                           for label, items in sorted(self.references.items())},
            'countries': exported,
        }


class ProfileImporter:

    def __init__(self, data, stdout=None):
        if data.get('format') != FORMAT_VERSION:
            raise CommandError(f'Unsupported format version: {data.get("format")} (expected {FORMAT_VERSION})')
        self.data = data
        self.stdout = stdout

    def _write(self, message):
        if self.stdout is not None:
            self.stdout.write(message)

    def check_references(self):
        """
        Checks that all referenced records exist with the same labels in this database.
        """
        errors = []
        for label, items in self.data['references'].items():
            model = apps.get_model(label)
            existing = {str(obj.pk): str(obj) for obj in model.objects.filter(pk__in=[int(pk) for pk in items])}
            for pk, expected in items.items():
                if pk not in existing:
                    errors.append(f'{label} #{pk} "{expected}" does not exist')
                elif existing[pk] != expected:
                    errors.append(f'{label} #{pk} is "{existing[pk]}" instead of "{expected}"')
        return errors

    def get_countries(self):
        countries = {}
        errors = []
        for code, profile in self.data['countries'].items():
            try:
                countries[code] = Country.objects.get(iso_3166_alpha2=code)
            except Country.DoesNotExist:
                errors.append(f'Country {code} ({profile["name_english"]}) does not exist')
        return countries, errors

    @staticmethod
    def check_fields(model, data, exclude, context):
        concrete, many_to_many = _fields(model, exclude)
        known = {f.attname for f in concrete} | {f.name for f in many_to_many}
        unknown = set(data) - known
        if unknown:
            raise CommandError(f'{context}: unknown {model._meta.label} fields {", ".join(sorted(unknown))}')

    def load(self, obj, data, exclude, context):
        """
        Sets the fields of a record from a dict and saves it. Records are restored as exported, without validation,
        since legacy records may not satisfy the rules for new ones.
        """
        model = type(obj)
        self.check_fields(model, data, exclude, context)
        concrete, many_to_many = _fields(model, exclude)
        for field in concrete:
            if field.attname in data:
                setattr(obj, field.attname, field.to_python(data[field.attname]))
        obj.save()
        for field in many_to_many:
            if field.name in data:
                getattr(obj, field.name).set(data[field.name])
        return obj

    def import_country(self, country, profile):
        code = country.iso_3166_alpha2
        if country.name_english != profile['name_english']:
            self._write(f'{code}: name differs ("{country.name_english}" here, "{profile["name_english"]}" '
                        f'in export)')

        self.load(country, profile['fields'], COUNTRY_EXCLUDE, code)

        institution_types = {}
        for data in profile['institution_types']:
            self.check_fields(CountryInstitutionType, data, INSTITUTION_TYPE_EXCLUDE, code)
            defaults = {k: v for k, v in data.items() if k != 'name_national'}
            institution_type, created = CountryInstitutionType.objects.get_or_create(
                country=country, name_national=data['name_national'], defaults=defaults)
            if created:
                self._write(f'{code}: created institution type "{institution_type.name_national}"')
            institution_types[institution_type.name_national] = institution_type

        country.qa_requirement_groups.all().delete()
        CountryQAARegulation.objects.filter(country=country).delete()
        country.incoming_tne_regulations.all().delete()

        counts = {'groups': 0, 'requirements': 0, 'regulations': 0, 'incoming TNE regulations': 0}
        for group_data in profile['groups']:
            group = self.load(CountryQARequirementGroup(country=country), group_data['fields'], GROUP_EXCLUDE, code)
            group.institution_types.set([institution_types[name] for name in group_data['institution_types']])
            counts['groups'] += 1
            for data in group_data['requirements']:
                self.load(CountryQARequirement(group=group), data, REQUIREMENT_EXCLUDE, code)
                counts['requirements'] += 1
            for data in group_data['regulations']:
                self.load(CountryQAARegulation(country=country, group=group), data, REGULATION_EXCLUDE, code)
                counts['regulations'] += 1
        for data in profile['regulations']:
            self.load(CountryQAARegulation(country=country), data, REGULATION_EXCLUDE, code)
            counts['regulations'] += 1
        for data in profile['incoming_tne_regulations']:
            self.load(CountryIncomingTneRegulation(country=country), data, INCOMING_TNE_EXCLUDE, code)
            counts['incoming TNE regulations'] += 1

        summary = ', '.join(f'{n} {label}' for label, n in counts.items())
        self._write(f'{code} ({country.name_english}): {summary}')
