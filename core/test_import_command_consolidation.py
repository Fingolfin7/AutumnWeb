import json
import os
import tempfile
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from core.models import Context, Projects, Sessions, SubProjects


def format_one_payload():
    return {
        'Client Work': {
            'Start Date': '01-02-2024',
            'Last Updated': '01-02-2024',
            'Total Time': 60.0,
            'Status': 'active',
            'Description': 'Imported work',
            'Context': 'Exported Context',
            'Tags': ['important'],
            'Sub Projects': {
                'Planning': {
                    'Start Date': '01-02-2024',
                    'Last Updated': '01-02-2024',
                    'Total Time': 60.0,
                    'Description': 'Planning work',
                }
            },
            'Session History': [
                {
                    'Date': '01-02-2024',
                    'Start Time': '09:00:00',
                    'End Time': '10:00:00',
                    'Sub-Projects': ['Planning'],
                    'Note': 'First import',
                }
            ],
        }
    }


class SessionUuidTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='session-uuid', password='password'
        )
        self.project = Projects.objects.create(
            user=self.user, name='UUID Project'
        )

    def test_user_and_uuid_are_unique_together(self):
        first = Sessions.objects.create(
            user=self.user, project=self.project
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            Sessions.objects.create(
                user=self.user,
                project=self.project,
                uuid=first.uuid,
            )


class ImportCommandConsolidationTests(TestCase):
    def setUp(self):
        self.command_user = User.objects.create_user(
            username='command-import', email='command-import@example.com'
        )

    def write_payload(self, payload):
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.json', delete=False, encoding='utf-8'
        ) as import_file:
            json.dump(payload, import_file)
            filepath = import_file.name
        self.addCleanup(lambda: os.path.exists(filepath) and os.unlink(filepath))
        return filepath

    def call_import(self, payload, *args, **options):
        call_command(
            'import',
            self.command_user.username,
            self.write_payload(payload),
            *args,
            stdout=StringIO(),
            **options,
        )

    def test_context_option_overrides_the_files_context(self):
        selected = Context.objects.create(
            user=self.command_user, name='Selected Context'
        )
        self.call_import(
            format_one_payload(), context=selected.name, tolerance=0.5, verbose=True
        )
        project = Projects.objects.get(user=self.command_user, name='Client Work')
        self.assertEqual(project.context, selected)

        self.call_import(
            {
                'Project One': format_one_payload()['Client Work'],
                'Project Two': format_one_payload()['Client Work'],
            },
            '--context',
            'New Context',
            '--create-context',
        )
        created = Context.objects.get(user=self.command_user, name='New Context')
        self.assertEqual(
            Projects.objects.filter(user=self.command_user, context=created).count(), 2
        )
        self.assertFalse(
            Context.objects.filter(
                user=self.command_user, name='Exported Context'
            ).exists()
        )

    def test_force_replaces_an_existing_project(self):
        self.call_import(format_one_payload())
        replacement = format_one_payload()
        replacement['Client Work']['Session History'][0]['Note'] = 'Replacement'

        self.call_import(replacement, force=True)

        self.assertEqual(
            Projects.objects.filter(user=self.command_user, name='Client Work').count(),
            1,
        )
        session = Sessions.objects.get(user=self.command_user)
        self.assertEqual(session.note, 'Replacement')

    def test_cli_files_with_only_subproject_totals_import(self):
        payload = format_one_payload()
        payload['Client Work']['Sub Projects'] = {'Planning': 60.0}

        self.call_import(payload, autumn_import=True)

        session = Sessions.objects.get(user=self.command_user)
        self.assertEqual([s.name for s in session.subprojects.all()], ['planning'])

    def test_merge_adds_new_subprojects_and_sessions(self):
        self.call_import(format_one_payload())
        merged = format_one_payload()
        merged_project = merged['Client Work']
        merged_project['Sub Projects']['Review'] = {
            'Start Date': '01-02-2024',
            'Last Updated': '01-02-2024',
            'Total Time': 30.0,
            'Description': 'Review work',
        }
        merged_project['Session History'] = [
            {
                'Date': '01-02-2024',
                'Start Time': '10:00:00',
                'End Time': '10:30:00',
                'Sub-Projects': ['Review'],
                'Note': 'Merged import',
            }
        ]
        merged_project['Total Time'] = 30.0

        self.call_import(merged, merge=True)

        self.assertEqual(Sessions.objects.filter(user=self.command_user).count(), 2)
        self.assertTrue(
            SubProjects.objects.filter(
                user=self.command_user, name='review'
            ).exists()
        )

    def test_a_failed_force_import_keeps_the_existing_project(self):
        self.call_import(format_one_payload())
        bad_status = format_one_payload()
        bad_status['Client Work']['Status'] = 'nonsense'
        bad_total = format_one_payload()
        bad_total['Client Work']['Total Time'] = 999

        for payload in (bad_status, bad_total):
            with self.subTest(payload=payload), self.assertRaises(CommandError):
                self.call_import(payload, force=True)
            session = Sessions.objects.get(user=self.command_user)
            self.assertEqual(session.note, 'First import')

    def test_a_merge_import_puts_a_new_project_in_the_files_context(self):
        self.call_import(format_one_payload(), merge=True)

        project = Projects.objects.get(user=self.command_user)
        self.assertEqual(project.context.name, 'Exported Context')

    def test_format_two_files_import_and_report_what_is_wrong_with_them(self):
        self.call_import({'format': 2, 'projects': []})

        with self.assertRaisesMessage(CommandError, 'projects: expected a list'):
            self.call_import({'format': 2})
