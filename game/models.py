from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class Wallet(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='wallet')
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('1000.00'))
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['user__username']

    def __str__(self):
        return f'{self.user.username}: {self.balance}'


class GameRound(models.Model):
    COLOR_RED = 'red'
    COLOR_GREEN = 'green'
    COLOR_VIOLET = 'violet'
    COLOR_CHOICES = [
        (COLOR_RED, 'Red'),
        (COLOR_GREEN, 'Green'),
        (COLOR_VIOLET, 'Violet'),
    ]

    STATUS_OPEN = 'open'
    STATUS_CLOSED = 'closed'
    STATUS_SETTLED = 'settled'
    STATUS_CHOICES = [
        (STATUS_OPEN, 'Open'),
        (STATUS_CLOSED, 'Closed'),
        (STATUS_SETTLED, 'Settled'),
    ]

    round_code = models.CharField(max_length=24, unique=True)
    starts_at = models.DateTimeField(default=timezone.now)
    closes_at = models.DateTimeField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_OPEN)
    result_color = models.CharField(max_length=10, choices=COLOR_CHOICES, blank=True)
    result_number = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(9)],
    )
    result_seed_hash = models.CharField(max_length=64, blank=True)
    result_seed = models.CharField(max_length=128, blank=True)
    total_stake = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    total_payout = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    house_profit = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    rtp_snapshot = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal('0.0000'))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-starts_at']

    def __str__(self):
        return self.round_code

    @property
    def seconds_left(self):
        return max(0, int((self.closes_at - timezone.now()).total_seconds()))

    @property
    def is_open_for_bets(self):
        return self.status == self.STATUS_OPEN and self.closes_at > timezone.now()

    @classmethod
    def current(cls):
        from .services import current_round

        return current_round()

    def settle(self, color=None, number=None):
        from .services import settle_round

        return settle_round(self, color=color, number=number)


class Bet(models.Model):
    TYPE_COLOR = 'color'
    TYPE_NUMBER = 'number'
    TYPE_COMBO = 'combo'
    TYPE_BIG = 'big'
    TYPE_SMALL = 'small'
    TYPE_CHOICES = [
        (TYPE_COLOR, 'Color'),
        (TYPE_NUMBER, 'Number'),
        (TYPE_COMBO, 'Color + Number'),
        (TYPE_BIG, 'Big'),
        (TYPE_SMALL, 'Small'),
    ]

    STATUS_PENDING = 'pending'
    STATUS_WON = 'won'
    STATUS_LOST = 'lost'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_WON, 'Won'),
        (STATUS_LOST, 'Lost'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='bets')
    round = models.ForeignKey(GameRound, on_delete=models.CASCADE, related_name='bets')
    bet_type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    color = models.CharField(max_length=10, choices=GameRound.COLOR_CHOICES, blank=True)
    number = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(9)],
    )
    stake = models.DecimalField(max_digits=10, decimal_places=2)
    odds_multiplier = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal('0.0000'))
    payout = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user.username} {self.bet_type} {self.stake}'

    @property
    def multiplier(self):
        if self.odds_multiplier:
            return self.odds_multiplier

        from .result_engine import payout_multiplier_for

        return payout_multiplier_for(self.bet_type, color=self.color, number=self.number)

    def is_winner(self, round_obj):
        color_match = self.color == round_obj.result_color
        number_match = self.number == round_obj.result_number
        if self.bet_type == self.TYPE_COLOR:
            return color_match
        if self.bet_type == self.TYPE_NUMBER:
            return number_match
        if self.bet_type == self.TYPE_BIG:
            return round_obj.result_number is not None and round_obj.result_number >= 5
        if self.bet_type == self.TYPE_SMALL:
            return round_obj.result_number is not None and round_obj.result_number <= 4
        return color_match and number_match

    def settle_against(self, round_obj):
        from .services import settle_bet

        return settle_bet(self, round_obj)


class WalletTransaction(models.Model):
    TYPE_BET_STAKE = 'bet_stake'
    TYPE_BET_PAYOUT = 'bet_payout'
    TYPE_WITHDRAW_HOLD = 'withdraw_hold'
    TYPE_WITHDRAW_REFUND = 'withdraw_refund'
    TYPE_ADMIN_ADJUSTMENT = 'admin_adjustment'
    TYPE_CHOICES = [
        (TYPE_BET_STAKE, 'Bet stake'),
        (TYPE_BET_PAYOUT, 'Bet payout'),
        (TYPE_WITHDRAW_HOLD, 'Withdraw hold'),
        (TYPE_WITHDRAW_REFUND, 'Withdraw refund'),
        (TYPE_ADMIN_ADJUSTMENT, 'Admin adjustment'),
    ]

    wallet = models.ForeignKey(Wallet, on_delete=models.CASCADE, related_name='transactions')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='wallet_transactions')
    transaction_type = models.CharField(max_length=24, choices=TYPE_CHOICES)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    balance_after = models.DecimalField(max_digits=14, decimal_places=2)
    bet = models.ForeignKey(Bet, null=True, blank=True, on_delete=models.SET_NULL, related_name='wallet_transactions')
    round = models.ForeignKey(GameRound, null=True, blank=True, on_delete=models.SET_NULL, related_name='wallet_transactions')
    withdraw = models.ForeignKey('Withdraw', null=True, blank=True, on_delete=models.SET_NULL, related_name='wallet_transactions')
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['transaction_type', '-created_at']),
        ]

    def __str__(self):
        return f'{self.user} {self.transaction_type} {self.amount}'


class RoundStats(models.Model):
    round = models.OneToOneField(GameRound, on_delete=models.CASCADE, related_name='stats')
    total_bets = models.PositiveIntegerField(default=0)
    total_stake = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    total_payout = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    house_profit = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    rtp = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal('0.0000'))
    max_liability = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    exposure_snapshot = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-round__starts_at']

    def __str__(self):
        return f'Stats for {self.round.round_code}'


class RiskEvent(models.Model):
    LEVEL_INFO = 'info'
    LEVEL_WARNING = 'warning'
    LEVEL_BLOCKED = 'blocked'
    LEVEL_CHOICES = [
        (LEVEL_INFO, 'Info'),
        (LEVEL_WARNING, 'Warning'),
        (LEVEL_BLOCKED, 'Blocked'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='risk_events')
    round = models.ForeignKey(GameRound, null=True, blank=True, on_delete=models.SET_NULL, related_name='risk_events')
    bet = models.ForeignKey(Bet, null=True, blank=True, on_delete=models.SET_NULL, related_name='risk_events')
    level = models.CharField(max_length=12, choices=LEVEL_CHOICES)
    code = models.CharField(max_length=64)
    message = models.CharField(max_length=255)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['level', '-created_at']),
            models.Index(fields=['code', '-created_at']),
        ]

    def __str__(self):
        return f'{self.level}: {self.code}'


class Withdraw(models.Model):
    STATUS_PENDING = 'pending'
    STATUS_SUCCESS = 'success'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_SUCCESS, 'Success'),
        (STATUS_FAILED, 'Failed'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='withdraws')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user.username} withdraw {self.amount}'

    def mark_success(self):
        from .services import mark_withdraw_success

        return mark_withdraw_success(self)

    def mark_failed(self):
        from .services import mark_withdraw_failed

        return mark_withdraw_failed(self)
