from decimal import Decimal

from django.db.models import Count, Sum

from .models import Bet, GameRound, RoundStats
from .result_engine import payout_for


def possible_outcomes():
    for color, _ in GameRound.COLOR_CHOICES:
        for number in range(10):
            yield color, number


def bet_wins_outcome(bet, color, number):
    if bet.bet_type == Bet.TYPE_COLOR:
        return bet.color == color
    if bet.bet_type == Bet.TYPE_NUMBER:
        return bet.number == number
    if bet.bet_type == Bet.TYPE_BIG:
        return number >= 5
    if bet.bet_type == Bet.TYPE_SMALL:
        return number <= 4
    if bet.bet_type == Bet.TYPE_COMBO:
        return bet.color == color and bet.number == number
    return False


def calculate_round_exposure(round_obj, extra_bet=None):
    pending_bets = list(round_obj.bets.filter(status=Bet.STATUS_PENDING))
    if extra_bet is not None:
        pending_bets.append(extra_bet)

    exposure = {}
    max_liability = Decimal('0.00')
    for color, number in possible_outcomes():
        liability = sum(
            payout_for(bet.stake, bet.multiplier)
            for bet in pending_bets
            if bet_wins_outcome(bet, color, number)
        )
        key = f'{color}:{number}'
        exposure[key] = str(liability)
        max_liability = max(max_liability, liability)

    return {
        'by_outcome': exposure,
        'max_liability': max_liability,
    }


def summarize_round(round_obj):
    aggregate = round_obj.bets.aggregate(
        total_bets=Count('id'),
        total_stake=Sum('stake'),
        total_payout=Sum('payout'),
    )
    total_stake = aggregate['total_stake'] or Decimal('0.00')
    total_payout = aggregate['total_payout'] or Decimal('0.00')
    rtp = Decimal('0.0000')
    if total_stake > 0:
        rtp = total_payout / total_stake

    exposure = calculate_round_exposure(round_obj)
    stats, _ = RoundStats.objects.update_or_create(
        round=round_obj,
        defaults={
            'total_bets': aggregate['total_bets'] or 0,
            'total_stake': total_stake,
            'total_payout': total_payout,
            'house_profit': total_stake - total_payout,
            'rtp': rtp,
            'max_liability': exposure['max_liability'],
            'exposure_snapshot': exposure['by_outcome'],
        },
    )
    return stats
