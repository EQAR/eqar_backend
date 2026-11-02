import json

from django.core.management import BaseCommand, CommandError

from countries.management.profiles import ProfileExporter
from countries.models import Country


class Command(BaseCommand):
    help = 'Export country profiles (QA requirements, regulations, TNE rules) as JSON, for import_country_profiles'

    def add_arguments(self, parser):
        parser.add_argument('countries', nargs='+', metavar='CODE', help='ISO 3166 alpha-2 code of a country')
        parser.add_argument('--output', '-o', help='Write to this file instead of standard output')

    def handle(self, *args, **options):
        countries = []
        for code in options['countries']:
            try:
                countries.append(Country.objects.get(iso_3166_alpha2=code.strip().upper()))
            except Country.DoesNotExist:
                raise CommandError(f'Unknown country: {code}')

        output = json.dumps(ProfileExporter().export(countries), indent=2, ensure_ascii=False)
        if options['output']:
            with open(options['output'], 'w', encoding='utf-8') as f:
                f.write(output + '\n')
        else:
            self.stdout.write(output)
