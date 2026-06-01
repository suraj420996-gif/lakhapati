from decimal import Decimal

from django import forms
from django.conf import settings

from .models import Bet, GameRound


class BetForm(forms.Form):
    bet_type = forms.ChoiceField(choices=Bet.TYPE_CHOICES)
    color = forms.ChoiceField(choices=[('', 'Choose color')] + GameRound.COLOR_CHOICES, required=False)
    number = forms.ChoiceField(choices=[('', 'Choose number')] + [(str(i), str(i)) for i in range(10)], required=False)
    stake = forms.DecimalField(
        min_value=Decimal('10.00'),
        max_value=settings.MAX_BET,
        max_digits=10,
        decimal_places=2,
    )

    def clean(self):
        cleaned_data = super().clean()
        bet_type = cleaned_data.get('bet_type')
        color = cleaned_data.get('color')
        number = cleaned_data.get('number')

        if bet_type in {Bet.TYPE_COLOR, Bet.TYPE_COMBO} and not color:
            self.add_error('color', 'Choose a color for this bet.')
        if bet_type in {Bet.TYPE_NUMBER, Bet.TYPE_COMBO} and number == '':
            self.add_error('number', 'Choose a number for this bet.')

        if number != '':
            cleaned_data['number'] = int(number)
        else:
            cleaned_data['number'] = None

        return cleaned_data


class WithdrawForm(forms.Form):
    amount = forms.DecimalField(
        min_value=Decimal('10.00'),
        max_digits=12,
        decimal_places=2,
        label='Withdraw points',
    )
