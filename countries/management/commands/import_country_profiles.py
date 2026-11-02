import json

from django.core.management import BaseCommand, CommandError
from django.db import transaction

from countries.management.profiles import ProfileImporter


class Command(BaseCommand):
    help = 'Import country profiles exported by export_country_profiles, replacing the QA requirements groups, ' \
           'regulations and incoming TNE rules of the countries concerned'

    def add_arguments(self, parser):
        parser.add_argument('file', help='JSON file written by export_country_profiles')
        parser.add_argument('--dry-run', '-n', action='store_true',
                            help='Report changes without writing to the database')

    def handle(self, *args, **options):
        with open(options['file'], encoding='utf-8') as f:
            data = json.load(f)

        importer = ProfileImporter(data, stdout=self.stdout)
        countries, errors = importer.get_countries()
        errors += importer.check_references()
        if errors:
            raise CommandError('Cannot import, the database does not match the export:\n' + '\n'.join(errors))

        with transaction.atomic():
            for code, profile in data['countries'].items():
                importer.import_country(countries[code], profile)
            if options['dry_run']:
                transaction.set_rollback(True)

        self.stdout.write(self.style.SUCCESS(
            f'{"[DRY RUN] " if options["dry_run"] else ""}Imported {len(countries)} country profiles'))
