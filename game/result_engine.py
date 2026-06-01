import hashlib
import secrets
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings

from .models import Bet, GameRound


MONEY_PLACES = Decimal('0.01')
ODDS_PLACES = Decimal('0.0001')


def quantize_money(value):
    return Decimal(value).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


def quantize_odds(value):
    return Decimal(value).quantize(ODDS_PLACES, rounding=ROUND_HALF_UP)


def target_rtp():
    configured = Decimal('1.00') - Decimal(settings.HOUSE_EDGE)
    return min(max(configured, Decimal(settings.MIN_RTP)), Decimal(settings.MAX_RTP))


def color_weights():
    weights = getattr(settings, 'RESULT_COLOR_WEIGHTS', {})
    return {
        GameRound.COLOR_RED: Decimal(weights.get(GameRound.COLOR_RED, 40)),
        GameRound.COLOR_GREEN: Decimal(weights.get(GameRound.COLOR_GREEN, 40)),
        GameRound.COLOR_VIOLET: Decimal(weights.get(GameRound.COLOR_VIOLET, 20)),
    }


def color_probability(color):
    weights = color_weights()
    total = sum(weights.values())
    if total <= 0:
        return Decimal('0')
    return weights.get(color, Decimal('0')) / total


def win_probability(bet_type, color='', number=None):
    if bet_type == Bet.TYPE_COLOR:
        return color_probability(color)
    if bet_type == Bet.TYPE_NUMBER:
        return Decimal('0.10')
    if bet_type == Bet.TYPE_BIG:
        return Decimal('0.50')
    if bet_type == Bet.TYPE_SMALL:
        return Decimal('0.50')
    if bet_type == Bet.TYPE_COMBO:
        return color_probability(color) * Decimal('0.10')
    return Decimal('0')


def payout_multiplier_for(bet_type, color='', number=None):
    if bet_type == Bet.TYPE_NUMBER:
        return Decimal('9.0000')
    if bet_type == Bet.TYPE_COLOR and color == GameRound.COLOR_VIOLET:
        return Decimal('4.5000')
    if bet_type in {Bet.TYPE_COLOR, Bet.TYPE_BIG, Bet.TYPE_SMALL}:
        return Decimal('1.9000')
    if bet_type == Bet.TYPE_COMBO:
        return Decimal('18.0000')
    return Decimal('0.0000')


def payout_for(stake, multiplier):
    return quantize_money(Decimal(stake) * Decimal(multiplier))


def _weighted_choice_from_int(weight_map, value):
    total = int(sum(weight_map.values()))
    if total <= 0:
        raise ValueError('Result weights must be greater than zero.')

    pick = value % total
    upto = 0
    for choice, weight in weight_map.items():
        upto += int(weight)
        if pick < upto:
            return choice
    return next(reversed(weight_map))


def new_round_commitment(round_code):
    seed = secrets.token_urlsafe(48)
    seed_hash = hashlib.sha256(f'{round_code}:{seed}'.encode()).hexdigest()
    return seed, seed_hash


def generate_result(round_obj):
    seed = round_obj.result_seed
    seed_hash = round_obj.result_seed_hash
    if not seed or not seed_hash:
        seed, seed_hash = new_round_commitment(round_obj.round_code)

    digest = hashlib.sha256(f'{round_obj.round_code}:{seed}:outcome'.encode()).hexdigest()
    number_value = int(digest[:16], 16)
    number = number_value % 10
    return {
        'color': color_for_number(number),
        'number': number,
        'seed': seed,
        'seed_hash': seed_hash,
    }


def color_for_number(number):
    if number in {0, 5}:
        return GameRound.COLOR_VIOLET
    if number in {1, 3, 7, 9}:
        return GameRound.COLOR_GREEN
    return GameRound.COLOR_RED
