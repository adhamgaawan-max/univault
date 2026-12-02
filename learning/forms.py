# SR-09: all user input is validated by these forms, and the database is only reached through the ORM,
# which sends input as query parameters (no SQL is ever built from user text).
import nh3
from django import forms

from .models import Announcement, Assignment, Grade, Module, Programme

# SR-10: only these tags are kept, everything else is removed
SAFE_TAGS = {"p", "br", "strong", "em", "ul", "ol", "li", "a"}
SAFE_ATTRIBUTES = {"a": {"href"}}


def sanitise(html):
    return nh3.clean(html, tags=SAFE_TAGS, attributes=SAFE_ATTRIBUTES,
                     url_schemes={"http", "https", "mailto"}, link_rel="noopener noreferrer")


class UploadForm(forms.Form):
    title = forms.CharField(max_length=200)
    file = forms.FileField()


class SubmissionForm(forms.Form):
    file = forms.FileField(help_text="PDF, Word, PowerPoint, Excel, image or ZIP, up to 20 MB")


class AssignmentForm(forms.ModelForm):
    class Meta:
        model = Assignment
        fields = ["title", "brief", "due_at", "max_mark"]
        widgets = {"due_at": forms.DateTimeInput(attrs={"type": "datetime-local"})}


class MarkForm(forms.ModelForm):
    class Meta:
        model = Grade
        fields = ["mark", "feedback"]

    def __init__(self, *args, max_mark=100, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["mark"].widget.attrs["max"] = max_mark
        self.max_mark = max_mark

    def clean_mark(self):
        mark = self.cleaned_data["mark"]
        if mark > self.max_mark:
            raise forms.ValidationError(f"The mark cannot be higher than {self.max_mark}.")
        return mark


class GradeChangeForm(forms.Form):
    new_mark = forms.IntegerField(min_value=0)
    reason = forms.CharField(max_length=255)


class AnnouncementForm(forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ["title", "body"]

    def clean_body(self):
        return sanitise(self.cleaned_data["body"])


class ThreadForm(forms.Form):
    title = forms.CharField(max_length=200)
    body = forms.CharField(widget=forms.Textarea)

    def clean_body(self):
        return sanitise(self.cleaned_data["body"])


class PostForm(forms.Form):
    body = forms.CharField(widget=forms.Textarea)

    def clean_body(self):
        return sanitise(self.cleaned_data["body"])


class ModuleForm(forms.ModelForm):
    class Meta:
        model = Module
        fields = ["programme", "code", "title", "description", "credits", "academic_year", "term"]

    def __init__(self, *args, allowed_programmes=None, **kwargs):
        super().__init__(*args, **kwargs)
        if allowed_programmes is not None:
            self.fields["programme"].queryset = allowed_programmes
            self.fields["programme"].required = True
