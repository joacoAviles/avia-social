"""Forms for the Unified Social Inbox."""

from django import forms

from .models import InboxMessage, InboxSLAConfig, SavedReply


class ReplyForm(forms.Form):
    body = forms.CharField(
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "placeholder": "Write a reply...",
                "class": "form-input w-full",
            }
        ),
    )


class InternalNoteForm(forms.Form):
    body = forms.CharField(
        widget=forms.Textarea(
            attrs={
                "rows": 2,
                "placeholder": "Add an internal note...",
                "class": "form-input w-full",
            }
        ),
    )


class AssignForm(forms.Form):
    assigned_to = forms.UUIDField(required=False)


class StatusForm(forms.Form):
    status = forms.ChoiceField(choices=InboxMessage.Status.choices)


class SentimentForm(forms.Form):
    sentiment = forms.ChoiceField(choices=InboxMessage.Sentiment.choices)


class BulkActionForm(forms.Form):
    message_ids = forms.CharField()
    action = forms.ChoiceField(
        choices=[
            ("mark_read", "Mark as Read"),
            ("resolve", "Resolve"),
            ("archive", "Archive"),
            ("assign", "Assign"),
        ]
    )
    value = forms.CharField(required=False)

    def clean_message_ids(self):
        raw = self.cleaned_data["message_ids"]
        return [mid.strip() for mid in raw.split(",") if mid.strip()]


class SavedReplyForm(forms.ModelForm):
    class Meta:
        model = SavedReply
        fields = ["title", "body"]
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": "form-input w-full",
                    "placeholder": "Reply title",
                }
            ),
            "body": forms.Textarea(
                attrs={
                    "class": "form-input w-full",
                    "rows": 4,
                    "placeholder": "Reply body. Use {sender_name}, {account_name}, {post_url} for variables.",
                }
            ),
        }


class SLAConfigForm(forms.ModelForm):
    class Meta:
        model = InboxSLAConfig
        fields = ["target_response_minutes", "is_active", "auto_resolve_on_reply"]
        widgets = {
            "target_response_minutes": forms.NumberInput(
                attrs={
                    "class": "form-input w-full",
                    "min": 1,
                }
            ),
        }


class AutoReplyRuleForm(forms.ModelForm):
    class Meta:
        from .models import AutoReplyRule

        model = AutoReplyRule
        fields = [
            "name",
            "enabled",
            "trigger",
            "social_account",
            "keywords",
            "reply_body",
            "dm_body",
            "attachment",
            "add_tag",
            "window_start",
            "window_end",
            "max_per_hour",
        ]
        widgets = {
            "keywords": forms.Textarea(attrs={"rows": 2, "placeholder": "precio, cotización, info"}),
            "reply_body": forms.Textarea(attrs={"rows": 4}),
            "dm_body": forms.Textarea(attrs={"rows": 4}),
            "window_start": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "window_end": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
        }

    def __init__(self, *args, workspace=None, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.social_accounts.models import SocialAccount

        self.fields["social_account"].queryset = SocialAccount.objects.filter(workspace=workspace)
        self.fields["social_account"].empty_label = "Todas las cuentas"
        from apps.media_library.models import MediaAsset

        self.fields["attachment"].queryset = MediaAsset.objects.filter(
            workspace=workspace, media_type__in=("video", "image", "gif")
        ).exclude(file="")
        self.fields["attachment"].empty_label = "Sin adjunto"
        for name, f in self.fields.items():
            if name != "enabled":
                f.widget.attrs.setdefault("class", "w-full border border-stone-200 rounded-lg px-3 py-2 text-sm")

    def clean(self):
        data = super().clean()
        trig = self.Meta.model.Trigger
        if data.get("trigger") in (trig.COMMENT_KEYWORD, trig.DM_KEYWORD) and not (data.get("keywords") or "").strip():
            self.add_error("keywords", "Escribe al menos una palabra clave.")
        is_comment = data.get("trigger") in (trig.COMMENT_KEYWORD, trig.COMMENT_ANY)
        if (data.get("dm_body") or "").strip() and not is_comment:
            self.add_error("dm_body", "El DM privado solo sirve en reglas de comentarios.")
        if data.get("attachment") and not is_comment and not (data.get("reply_body") or "").strip():
            self.add_error("reply_body", "En reglas de mensajes, el adjunto va después del texto de la respuesta.")
        if not any((data.get(k) or "").strip() for k in ("reply_body", "dm_body", "add_tag")) and not data.get(
            "attachment"
        ):
            self.add_error("reply_body", "Escribe una respuesta, un DM privado, un adjunto o una etiqueta.")
        if bool(data.get("window_start")) != bool(data.get("window_end")):
            self.add_error("window_end", "Pon hora de inicio y de término, o deja ambas vacías.")
        return data
