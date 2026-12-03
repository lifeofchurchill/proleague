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
