from django import forms


class GenerateFixturesForm(forms.Form):
    start_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text="First match day. Fixtures fill the season's match days and kick-off slots from here.",
    )
    shuffle = forms.BooleanField(required=False, initial=True, label="Random draw (shuffle the clubs)")
    replace = forms.BooleanField(
        required=False, label="Replace the fixtures already drawn (only allowed before any result is in)"
    )


class NewSeasonForm(forms.Form):
    copy_players = forms.BooleanField(required=False, initial=True, label="Copy the team sheets too")
    confirm = forms.BooleanField(label="Yes, archive the current season and start the next one")


class ManualScoreForm(forms.Form):
    home_goals = forms.IntegerField(min_value=0, max_value=99)
    away_goals = forms.IntegerField(min_value=0, max_value=99)
    # Cup games only: shoot-out score when the game ends level
    home_pens = forms.IntegerField(min_value=0, max_value=99, required=False)
    away_pens = forms.IntegerField(min_value=0, max_value=99, required=False)

    def clean(self):
        cleaned = super().clean()
        pens = (cleaned.get("home_pens"), cleaned.get("away_pens"))
        if (pens[0] is None) != (pens[1] is None):
            raise forms.ValidationError("Fill in both penalty scores, or leave both empty.")
        if pens[0] is not None and cleaned.get("home_goals") != cleaned.get("away_goals"):
            raise forms.ValidationError("Penalties only apply when the score is level.")
        return cleaned
