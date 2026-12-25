import json
import os
from datetime import datetime
from django.utils import timezone
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Prefetch, Q
from AutumnWeb import settings
from core.models import Projects, SubProjects, Context, Tag, Sessions
from core.export2 import build_format2_export
from core.totals import annotate_project_totals, annotate_subproject_totals
from core.utils import json_compress


class Command(BaseCommand):
    help = 'Export data from database to a JSON file.'

    def add_arguments(self, parser):
        parser.add_argument('username', type=str, help='Username of the user to export')
        parser.add_argument('--output_file', type=str, help='File name for the export, saved in Exports/')
        parser.add_argument('--project', type=str, help='Project name to export')
        parser.add_argument('--compress', action='store_true', help='Compress the output JSON file')
        parser.add_argument('--autumn_compatible', action='store_true', help='Format 1 only: write what the Autumn CLI reads')
        parser.add_argument(
            '--format',
            type=int,
            choices=(1, 2),
            default=2,
            help='Export format version (default: 2)',
        )
        parser.add_argument(
            '--context',
            type=str,
            help='Filter to a single context (id or exact name). Example: --context 3 or --context "General"',
        )
        parser.add_argument(
            '--tags',
            nargs='*',
            help='Filter to projects that have ANY of the provided tags (ids or exact names). Example: --tags 1 2 or --tags "Work" "Python"',
        )

    def handle(self, *args, **options):
        try:
            user = User.objects.get(username=options['username'])
        except User.DoesNotExist:
            raise CommandError(f"User '{options['username']}' does not exist")

        annotated_subprojects = annotate_subproject_totals(
            SubProjects.objects.filter(user=user)
        )
        base_qs = annotate_project_totals(
            Projects.objects.filter(user=user)
        ).select_related("context").prefetch_related(
            "tags",
            Prefetch("subprojects", queryset=annotated_subprojects),
        )

        if options['context']:
            context_val = options['context'].strip()
            if context_val.isdigit():
                ctx = Context.objects.filter(user=user, id=int(context_val)).first()
            else:
                ctx = Context.objects.filter(user=user, name=context_val).first()

            if ctx is None:
                raise CommandError(f"Context not found for user '{user.username}': {context_val}")
            base_qs = base_qs.filter(context=ctx)

        tag_vals = [tag.strip() for tag in options['tags'] or [] if tag.strip()]
        if tag_vals:
            resolved_ids = list(
                Tag.objects.filter(user=user).filter(
                    Q(id__in=[int(tag) for tag in tag_vals if tag.isdigit()])
                    | Q(name__in=[tag for tag in tag_vals if not tag.isdigit()])
                ).values_list('id', flat=True)
            )
            if not resolved_ids:
                raise CommandError(
                    "No matching tags found for the provided --tags values. "
                    "Expected tag ids or exact tag names."
                )

            base_qs = base_qs.filter(tags__id__in=resolved_ids).distinct()

        if options["project"]:
            projects = base_qs.filter(name=options["project"])
        else:
            projects = base_qs

        if options['output_file']:
            filename = options['output_file']
        elif options['project']:
            filename = f"{options['project']}.json"
        else:
            filename = f"Export_{datetime.now().strftime('%m-%d-%Y_%H-%M-%S')}.json"
        filepath = os.path.join(settings.BASE_DIR, "Exports", filename)
        os.makedirs(os.path.dirname(filepath), exist_ok=True)

        if not filepath.endswith('.json'):
            filepath += '.json'

        autumn_compatible = options['autumn_compatible']

        project_data = {}

        if options['format'] == 2:
            project_data = build_format2_export(
                Sessions.objects.filter(
                    user=user,
                    project_id__in=projects.values('id'),
                    end_time__isnull=False,
                )
            )
            projects = []

        for project in projects:
            start_date = timezone.localtime(project.start_date)
            last_updated = timezone.localtime(project.derived_last_updated)
            project_obj = {
                'Start Date': start_date.strftime('%m-%d-%Y'),
                'Last Updated': last_updated.strftime('%m-%d-%Y'),
                'Total Time': project.derived_total_time,
                'Status': project.status,
                'Description': project.description or '',
                'Sub Projects': {},
                'Session History': [],
            }

            if not autumn_compatible:
                project_obj["Context"] = project.context.name if project.context else ""
                project_obj["Tags"] = [t.name for t in project.tags.all()]

            for subproject in project.subprojects.all():
                if autumn_compatible:
                    project_obj['Sub Projects'][subproject.name] = subproject.derived_total_time
                else:
                    start_date = timezone.localtime(subproject.start_date)
                    last_updated = timezone.localtime(subproject.derived_last_updated)
                    project_obj['Sub Projects'][subproject.name] = {
                        'Start Date': start_date.strftime('%m-%d-%Y'),
                        'Last Updated': last_updated.strftime('%m-%d-%Y'),
                        'Total Time': subproject.derived_total_time,
                        'Description': subproject.description or '',
                    }

            project_sessions = project.sessions.filter(end_time__isnull=False)
            for session in reversed(project_sessions):  # oldest to newest
                start_time = timezone.localtime(session.start_time)
                end_time = timezone.localtime(session.end_time)
                project_obj['Session History'].append({
                    'Date': end_time.strftime('%m-%d-%Y'),
                    'Start Time': start_time.strftime('%H:%M:%S'),
                    'End Time': end_time.strftime('%H:%M:%S'),
                    'Sub-Projects': [subproject.name for subproject in session.subprojects.all()],
                    'Duration': session.duration,
                    'Note': session.note or "",
                })

            project_data[project.name] = project_obj

        with open(filepath, 'w') as json_writer:
            if options['compress']:
                json.dump(json_compress(project_data), json_writer)
            else:
                json.dump(project_data, json_writer, indent=4)

        self.stdout.write(self.style.SUCCESS(f'Data successfully exported to {filepath}'))
