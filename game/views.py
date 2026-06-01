from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import Count, Sum
from django.http import JsonResponse
from django.shortcuts import redirect, render

from .forms import BetForm, WithdrawForm
from .models import Bet, GameRound, Wallet
from .models import Withdraw
from .services import create_withdraw_request, get_wallet, place_bet, refresh_rounds


@login_required
def game_room(request):
    current_round = refresh_rounds()
    wallet = get_wallet(request.user)

    if request.method == 'POST':
        form = BetForm(request.POST)
        current_round = refresh_rounds()
        wallet.refresh_from_db()

        if not current_round.is_open_for_bets:
            messages.error(request, 'This round is closed. Please try the next round.')
            return redirect('game_room')

        if form.is_valid():
            try:
                place_bet(request.user, current_round, form.cleaned_data)
            except ValidationError as exc:
                form.add_error(None, exc.messages[0])
            else:
                messages.success(request, 'Bet placed successfully.')
                return redirect('game_room')
    else:
        form = BetForm(initial={'bet_type': Bet.TYPE_COLOR, 'color': GameRound.COLOR_GREEN, 'stake': Decimal('10.00')})

    recent_results = GameRound.objects.filter(status=GameRound.STATUS_SETTLED).order_by('-starts_at')[:10]
    my_bets = Bet.objects.filter(user=request.user).select_related('round')[:10]
    leaderboard = (
        Wallet.objects.select_related('user')
        .annotate(total_bets=Count('user__bets'), total_won=Sum('user__bets__payout'))
        .order_by('-balance')[:8]
    )

    return render(
        request,
        'game/game_room.html',
        {
            'form': form,
            'wallet': wallet,
            'current_round': current_round,
            'recent_results': recent_results,
            'my_bets': my_bets,
            'leaderboard': leaderboard,
            'colors': GameRound.COLOR_CHOICES,
            'numbers': range(10),
        },
    )


@login_required
def game_state(request):
    current_round = refresh_rounds()
    wallet = get_wallet(request.user)
    latest_bet = (
        Bet.objects.filter(user=request.user)
        .exclude(status=Bet.STATUS_PENDING)
        .select_related('round')
        .order_by('-created_at')
        .first()
    )
    recent_bets = [
        {
            'round': bet.round.round_code,
            'pick': bet_pick_label(bet),
            'result': bet_round_result_label(bet),
            'result_color': bet.round.result_color,
            'result_number': bet.round.result_number,
            'stake': str(bet.stake),
            'status': bet.status,
            'status_label': bet.get_status_display(),
            'payout': str(bet.payout),
        }
        for bet in Bet.objects.filter(user=request.user).select_related('round')[:10]
    ]
    recent_results = [
        {
            'round': result.round_code,
            'color': result.result_color,
            'number': result.result_number,
        }
        for result in GameRound.objects.filter(status=GameRound.STATUS_SETTLED).order_by('-starts_at')[:5]
    ]
    leaderboard = [
        {'username': item.user.username, 'balance': str(item.balance)}
        for item in Wallet.objects.select_related('user').order_by('-balance')[:5]
    ]

    return JsonResponse(
        {
            'round': current_round.round_code,
            'seconds_left': current_round.seconds_left,
            'wallet': str(wallet.balance),
            'latest_bet': bet_result_payload(latest_bet),
            'recent_bets': recent_bets,
            'recent_results': recent_results,
            'leaderboard': leaderboard,
        }
    )


def bet_pick_label(bet):
    parts = [bet.get_bet_type_display()]
    if bet.color:
        parts.append(bet.get_color_display())
    if bet.number is not None:
        parts.append(str(bet.number))
    return ' / '.join(parts)


def bet_round_result_label(bet):
    if bet.round.result_number is None:
        return 'Waiting'
    return f'{bet.round.get_result_color_display()} / {bet.round.result_number}'


def bet_result_payload(bet):
    if bet is None:
        return None

    return {
        'id': bet.id,
        'round': bet.round.round_code,
        'status': bet.status,
        'status_label': bet.get_status_display(),
        'stake': str(bet.stake),
        'payout': str(bet.payout),
        'pick': bet_pick_label(bet),
    }


@login_required
def withdrawal_history(request):

    withdrawals = Withdraw.objects.filter(user=request.user).order_by('-created_at')

    context = {
        'withdrawals': withdrawals
    }

    return render( request,'game/withdrawal_history.html', context) 


@login_required
def withdraw_points(request):
    wallet = get_wallet(request.user)

    if request.method == 'POST':
        form = WithdrawForm(request.POST)
        wallet.refresh_from_db()
        if form.is_valid():
            amount = form.cleaned_data['amount']
            try:
                create_withdraw_request(request.user, amount)
            except ValidationError as exc:
                form.add_error('amount', exc.messages[0])
            else:
                messages.success(request, 'Withdraw request submitted. Admin will update the status.')
                return redirect('withdraw_history')
    else:
        form = WithdrawForm(initial={'amount': Decimal('10.00')})

    withdrawals = Withdraw.objects.filter(user=request.user).order_by('-created_at')[:10]
    return render(
        request,
        'game/withdraw.html',
        {
            'form': form,
            'wallet': wallet,
            'withdrawals': withdrawals,
        },
    )
