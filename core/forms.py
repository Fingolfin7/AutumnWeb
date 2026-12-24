from django import forms
from .models import Projects, SubProjects, Context, Tag


class ScheduledReminderForm(forms.Form):
    """Owned schedule fields; local date/time are profile-local.

    A schedule targets exactly one of a project (optionally narrowed to some of
    its subprojects), a context, or a tag.
    """

    target = forms.ChoiceField(choices=(("project", "Project"), ("context", "Context"), ("tag", "Tag")))
    project = forms.ModelChoiceField(queryset=Projects.objects.none(), required=False)
    context = forms.ModelChoiceField(queryset=Context.objects.none(), required=False)
    tag = forms.ModelChoiceField(queryset=Tag.objects.none(), required=False)
    subprojects = forms.ModelMultipleChoiceField(queryset=SubProjects.objects.none(), required=False)
    local_date = forms.DateField()
    local_time = forms.TimeField()
    cadence = forms.ChoiceField(choices=(("once", "Once"), ("daily", "Daily"), ("weekly", "Weekly")))
    message = forms.CharField(required=False, max_length=240)
    version = forms.IntegerField(required=False)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["project"].queryset = Projects.objects.filter(user=user).exclude(
            status__in=["archived", "complete"]
        )
        self.fields["context"].queryset = Context.objects.filter(user=user)
        self.fields["tag"].queryset = Tag.objects.filter(user=user)
        self.fields["subprojects"].queryset = SubProjects.objects.filter(user=user).exclude(
            parent_project__status__in=["archived", "complete"]
        )

    def clean(self):
        cleaned = super().clean()
        target = cleaned.get("target")
        if target in {"context", "tag"}:
            if cleaned.get(target) is None:
                self.add_error(target, f"Choose a {target}.")
            # A context or tag already names its own scope; drop the project
            # fields so the service never sees two targets.
            for unused in {"project", "context", "tag"} - {target}:
                cleaned[unused] = None
            cleaned["subprojects"] = self.fields["subprojects"].queryset.none()
            return cleaned

        cleaned["context"] = None
        cleaned["tag"] = None
        project = cleaned.get("project")
        if project is None:
            self.add_error("project", "Choose a project.")
            return cleaned
        subprojects = cleaned.get("subprojects") or []
        if any(item.parent_project_id != project.pk for item in subprojects):
            self.add_error("subprojects", "Choose subprojects from the selected project.")
        return cleaned
