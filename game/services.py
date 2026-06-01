from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from .models import Bet, GameRound, RiskEvent, Wallet, WalletTransaction, Withdraw
from .result_engine import generate_result, new_round_commitment, payout_for, payout_multiplier_for
from .stats import calculate_round_exposure, summarize_round


@dataclass
class PendingBetExposure:
    stake: Decimal
    multiplier: Decimal
    bet_type: str
    color: str = ''
    number: int | None = None

    @property
    def payout(self):
        return payout_for(self.stake, self.multiplier)

    def is_winner(self, color, number):
        if self.bet_type == Bet.TYPE_COLOR:
            return self.color == color
        if self.bet_type == Bet.TYPE_NUMBER:
            return self.number == number
        if self.bet_type == Bet.TYPE_BIG:
            return number >= 5
        if self.bet_type == Bet.TYPE_SMALL:
            return number <= 4
        if self.bet_type == Bet.TYPE_COMBO:
            return self.color == color and self.number == number
        return False


def get_wallet(user):
    wallet, _ = Wallet.objects.get_or_create(user=user, defaults={'balance': settings.STARTING_POINTS})
    return wallet


def record_risk_event(level, code, message, user=None, round_obj=None, bet=None, metadata=None):
    return RiskEvent.objects.create(
        user=user,
        round=round_obj,
        bet=bet,
        level=level,
        code=code,
        message=message,
        metadata=metadata or {},
    )


def record_wallet_transaction(wallet, transaction_type, amount, *, bet=None, round_obj=None, withdraw=None, note=''):
    return WalletTransaction.objects.create(
        wallet=wallet,
        user=wallet.user,
        transaction_type=transaction_type,
        amount=amount,
        balance_after=wallet.balance,
        bet=bet,
        round=round_obj,
        withdraw=withdraw,
        note=note,
    )


def risk_validation_error(user_message, code, message, metadata=None):
    exc = ValidationError(user_message)
    exc.risk_code = code
    exc.risk_message = message
    exc.risk_metadata = metadata or {}
    return exc


def refresh_rounds():
    now = timezone.now()
    for round_obj in GameRound.objects.filter(status=GameRound.STATUS_OPEN, closes_at__lte=now):
        settle_round(round_obj)
    return current_round()


def current_round():
    now = timezone.now()
    round_obj = GameRound.objects.filter(status=GameRound.STATUS_OPEN, closes_at__gt=now).order_by('closes_at').first()
    if round_obj:
        return round_obj

    for _ in range(3):
        suffix = timezone.now().strftime('%Y%m%d%H%M%S%f')
        round_code = f'R{suffix}'
        seed, seed_hash = new_round_commitment(round_code)
        try:
            return GameRound.objects.create(
                round_code=round_code,
                starts_at=now,
                closes_at=now + timedelta(seconds=30),
                result_seed=seed,
                result_seed_hash=seed_hash,
            )
        except IntegrityError:
            continue
    return GameRound.objects.filter(status=GameRound.STATUS_OPEN, closes_at__gt=now).order_by('closes_at').first()


def validate_bet_limits(user, round_obj, stake, multiplier, bet_type, color='', number=None):
    today = timezone.localdate()
    daily_profit = (
        GameRound.objects.filter(status=GameRound.STATUS_SETTLED, starts_at__date=today)
        .aggregate(total=Sum('house_profit'))
        .get('total')
        or Decimal('0.00')
    )
    if daily_profit < -Decimal(settings.MAX_PLATFORM_DAILY_LOSS):
        raise risk_validation_error(
            'Betting is paused for risk control. Please try again later.',
            'daily_loss_limit_reached',
            'Bet rejected because platform daily loss limit was reached.',
            metadata={
                'daily_profit': str(daily_profit),
                'max_platform_daily_loss': str(settings.MAX_PLATFORM_DAILY_LOSS),
            },
        )

    user_round_bets = Bet.objects.filter(user=user, round=round_obj).count()
    if user_round_bets >= settings.MAX_BETS_PER_ROUND_PER_USER:
        raise risk_validation_error(
            'You have reached the bet limit for this round.',
            'round_bet_count_exceeded',
            'Bet rejected because user exceeded per-round bet count.',
            metadata={'limit': settings.MAX_BETS_PER_ROUND_PER_USER},
        )

    recent_cutoff = timezone.now() - timedelta(minutes=1)
    recent_bets = Bet.objects.filter(user=user, created_at__gte=recent_cutoff).count()
    if recent_bets >= settings.MAX_BETS_PER_MINUTE_PER_USER:
        raise risk_validation_error(
            'Too many bets too quickly. Please wait a moment.',
            'bet_velocity_exceeded',
            'Bet rejected because user exceeded bet velocity limit.',
            metadata={'limit': settings.MAX_BETS_PER_MINUTE_PER_USER},
        )

    if stake > Decimal(settings.MAX_BET):
        raise risk_validation_error(
            f'Maximum bet is {settings.MAX_BET}.',
            'max_bet_exceeded',
            'Bet rejected because stake exceeded MAX_BET.',
            metadata={'stake': str(stake), 'max_bet': str(settings.MAX_BET)},
        )

    possible_payout = payout_for(stake, multiplier)
    if possible_payout > Decimal(settings.MAX_WIN):
        raise risk_validation_error(
            f'Maximum possible win is {settings.MAX_WIN}.',
            'max_win_exceeded',
            'Bet rejected because possible payout exceeded MAX_WIN.',
            metadata={'payout': str(possible_payout), 'max_win': str(settings.MAX_WIN)},
        )

    pending = PendingBetExposure(
        stake=stake,
        multiplier=multiplier,
        bet_type=bet_type,
        color=color or '',
        number=number,
    )
    exposure = calculate_round_exposure(round_obj, extra_bet=pending)
    if exposure['max_liability'] > Decimal(settings.MAX_ROUND_EXPOSURE):
        raise risk_validation_error(
            'This round is full for that selection. Please try a smaller bet or the next round.',
            'round_exposure_exceeded',
            'Bet rejected because round exposure exceeded MAX_ROUND_EXPOSURE.',
            metadata={
                'max_liability': str(exposure['max_liability']),
                'max_round_exposure': str(settings.MAX_ROUND_EXPOSURE),
            },
        )


def place_bet(user, round_obj, cleaned_data):
    stake = cleaned_data['stake']
    bet_type = cleaned_data['bet_type']
    color = cleaned_data.get('color') or ''
    number = cleaned_data.get('number')
    multiplier = payout_multiplier_for(bet_type, color=color, number=number)

    try:
        with transaction.atomic():
            locked_round = GameRound.objects.select_for_update().get(pk=round_obj.pk)
            if not locked_round.is_open_for_bets:
                raise ValidationError('This round is closed. Please try the next round.')

            wallet = Wallet.objects.select_for_update().get(user=user)
            if wallet.balance < stake:
                raise ValidationError('Insufficient wallet balance.')

            validate_bet_limits(user, locked_round, stake, multiplier, bet_type, color=color, number=number)

            bet = Bet.objects.create(
                user=user,
                round=locked_round,
                bet_type=bet_type,
                color=color,
                number=number,
                stake=stake,
                odds_multiplier=multiplier,
            )
            wallet.balance -= stake
            wallet.save(update_fields=['balance'])
            record_wallet_transaction(
                wallet,
                WalletTransaction.TYPE_BET_STAKE,
                -stake,
                bet=bet,
                round_obj=locked_round,
                note='Bet stake debit',
            )
            summarize_round(locked_round)
            return bet
    except ValidationError as exc:
        if hasattr(exc, 'risk_code'):
            record_risk_event(
                RiskEvent.LEVEL_BLOCKED,
                exc.risk_code,
                exc.risk_message,
                user=user,
                round_obj=round_obj,
                metadata=exc.risk_metadata,
            )
        raise


def settle_bet(bet, round_obj):
    if bet.status != Bet.STATUS_PENDING:
        return bet

    if bet.is_winner(round_obj):
        bet.status = Bet.STATUS_WON
        bet.payout = payout_for(bet.stake, bet.multiplier)
        wallet = Wallet.objects.select_for_update().get(user=bet.user)
        wallet.balance += bet.payout
        wallet.save(update_fields=['balance'])
        record_wallet_transaction(
            wallet,
            WalletTransaction.TYPE_BET_PAYOUT,
            bet.payout,
            bet=bet,
            round_obj=round_obj,
            note='Bet payout credit',
        )
    else:
        bet.status = Bet.STATUS_LOST
        bet.payout = Decimal('0.00')

    bet.save(update_fields=['status', 'payout'])
    return bet


def settle_round(round_obj, color=None, number=None):
    with transaction.atomic():
        locked_round = GameRound.objects.select_for_update().get(pk=round_obj.pk)
        if locked_round.status == GameRound.STATUS_SETTLED:
            return locked_round

        result = generate_result(locked_round)
        locked_round.status = GameRound.STATUS_SETTLED
        locked_round.result_color = color if color is not None else result['color']
        locked_round.result_number = number if number is not None else result['number']
        locked_round.result_seed = result['seed']
        locked_round.result_seed_hash = result['seed_hash']
        locked_round.save(
            update_fields=[
                'status',
                'result_color',
                'result_number',
                'result_seed',
                'result_seed_hash',
            ]
        )

        for bet in locked_round.bets.select_for_update().select_related('user').filter(status=Bet.STATUS_PENDING):
            settle_bet(bet, locked_round)

        stats = summarize_round(locked_round)
        locked_round.total_stake = stats.total_stake
        locked_round.total_payout = stats.total_payout
        locked_round.house_profit = stats.house_profit
        locked_round.rtp_snapshot = stats.rtp
        locked_round.save(update_fields=['total_stake', 'total_payout', 'house_profit', 'rtp_snapshot'])
        return locked_round


def create_withdraw_request(user, amount):
    with transaction.atomic():
        wallet = Wallet.objects.select_for_update().get(user=user)
        if wallet.balance < amount:
            raise ValidationError('Insufficient wallet balance.')

        wallet.balance -= amount
        wallet.save(update_fields=['balance'])
        withdraw = Withdraw.objects.create(user=user, amount=amount)
        record_wallet_transaction(
            wallet,
            WalletTransaction.TYPE_WITHDRAW_HOLD,
            -amount,
            withdraw=withdraw,
            note='Withdrawal hold',
        )
        return withdraw


def mark_withdraw_success(withdraw_obj):
    with transaction.atomic():
        withdraw = Withdraw.objects.select_for_update().get(pk=withdraw_obj.pk)
        if withdraw.status != Withdraw.STATUS_PENDING:
            return withdraw
        withdraw.status = Withdraw.STATUS_SUCCESS
        withdraw.processed_at = timezone.now()
        withdraw.save(update_fields=['status', 'processed_at'])
        return withdraw


def mark_withdraw_failed(withdraw_obj):
    with transaction.atomic():
        withdraw = Withdraw.objects.select_for_update().get(pk=withdraw_obj.pk)
        if withdraw.status != Withdraw.STATUS_PENDING:
            return withdraw

        wallet = Wallet.objects.select_for_update().get(user=withdraw.user)
        wallet.balance += withdraw.amount
        wallet.save(update_fields=['balance'])
        withdraw.status = Withdraw.STATUS_FAILED
        withdraw.processed_at = timezone.now()
        withdraw.save(update_fields=['status', 'processed_at'])
        record_wallet_transaction(
            wallet,
            WalletTransaction.TYPE_WITHDRAW_REFUND,
            withdraw.amount,
            withdraw=withdraw,
            note='Withdrawal refund',
        )
        return withdraw
