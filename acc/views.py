from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.conf import settings
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.urls import reverse_lazy

from game.forms import BetForm
from game.models import Bet, GameRound, Wallet
from game.services import place_bet, refresh_rounds

from .forms import CleanAuthenticationForm, CleanUserCreationForm


def get_or_create_wallet(user):
    wallet, created = Wallet.objects.get_or_create(user=user, defaults={'balance': settings.STARTING_POINTS})
    return wallet, created


def mask_username(username):
    visible_length = max(1, (len(username) + 1) // 2)
    return f'{username[:visible_length]}{"*" * (len(username) - visible_length)}'


def home(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        form = CleanAuthenticationForm(request, data=request.POST)
        if form.is_valid():
            login(request, form.get_user())
            return redirect('dashboard')
    else:
        form = CleanAuthenticationForm()

    top_winners = [
        {
            'username': mask_username(item.user.username),
            'balance': item.balance,
        }
        for item in Wallet.objects.select_related('user').order_by('-balance')[:10]
    ]

    return render(request, 'acc/home.html', {'form': form, 'top_winners': top_winners})


class UserLoginView(LoginView):
    authentication_form = CleanAuthenticationForm
    redirect_authenticated_user = True
    template_name = 'acc/login.html'


class UserLogoutView(LogoutView):
    next_page = reverse_lazy('home')


def register(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        form = CleanUserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            wallet, _ = get_or_create_wallet(user)
            login(request, user)
            messages.success(request, f'Your account is ready. You received {wallet.balance} points.')
            return redirect('dashboard')
    else:
        form = CleanUserCreationForm()

    return render(request, 'acc/register.html', {'form': form})


@login_required
def dashboard(request):
    wallet, created = get_or_create_wallet(request.user)
    if created:
        messages.success(request, f'Welcome back. Your wallet received {wallet.balance} points.')

    current_round = refresh_rounds()

    if request.method == 'POST':
        form = BetForm(request.POST)
        current_round = refresh_rounds()
        wallet.refresh_from_db()

        if not current_round.is_open_for_bets:
            messages.error(request, 'This round is closed. Please try the next round.')
            return redirect('dashboard')

        if form.is_valid():
            try:
                place_bet(request.user, current_round, form.cleaned_data)
            except ValidationError as exc:
                form.add_error(None, exc.messages[0])
            else:
                messages.success(request, 'Bet placed successfully.')
                return redirect('dashboard')
    else:
        form = BetForm(initial={'bet_type': Bet.TYPE_COLOR, 'color': GameRound.COLOR_GREEN, 'stake': Decimal('10.00')})

    wallet.refresh_from_db()
    recent_bets = Bet.objects.filter(user=request.user).select_related('round')[:10]
    latest_settled_bet = (
        Bet.objects.filter(user=request.user)
        .exclude(status=Bet.STATUS_PENDING)
        .order_by('-created_at')
        .first()
    )
    recent_results = GameRound.objects.filter(status=GameRound.STATUS_SETTLED).order_by('-starts_at')[:10]

    return render(
        request,
        'acc/dashboard.html',
        {
            'form': form,
            'wallet': wallet,
            'current_round': current_round,
            'recent_bets': recent_bets,
            'latest_settled_bet': latest_settled_bet,
            'recent_results': recent_results,
        },
    )
