from decimal import Decimal
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from .models import Bet, GameRound, RiskEvent, WalletTransaction, Withdraw
from .services import create_withdraw_request, get_wallet, mark_withdraw_failed, place_bet, settle_round


class GameMoneyFlowTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='player1', password='pass12345')
        self.wallet = get_wallet(self.user)
        self.round = GameRound.objects.create(
            round_code='RTEST001',
            starts_at=timezone.now(),
            closes_at=timezone.now() + timedelta(seconds=30),
        )

    def test_place_bet_debits_wallet_and_records_transaction(self):
        bet = place_bet(
            self.user,
            self.round,
            {
                'bet_type': Bet.TYPE_COLOR,
                'color': GameRound.COLOR_GREEN,
                'number': None,
                'stake': Decimal('10.00'),
            },
        )

        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.balance, Decimal('990.00'))
        self.assertEqual(bet.odds_multiplier, Decimal('1.9000'))
        self.assertTrue(
            WalletTransaction.objects.filter(
                user=self.user,
                transaction_type=WalletTransaction.TYPE_BET_STAKE,
                amount=Decimal('-10.00'),
            ).exists()
        )

    def test_settle_round_pays_winner_once(self):
        place_bet(
            self.user,
            self.round,
            {
                'bet_type': Bet.TYPE_COLOR,
                'color': GameRound.COLOR_GREEN,
                'number': None,
                'stake': Decimal('10.00'),
            },
        )

        settle_round(self.round, color=GameRound.COLOR_GREEN, number=3)
        settle_round(self.round, color=GameRound.COLOR_GREEN, number=3)

        self.wallet.refresh_from_db()
        bet = Bet.objects.get(user=self.user)
        self.assertEqual(bet.status, Bet.STATUS_WON)
        self.assertEqual(bet.payout, Decimal('19.00'))
        self.assertEqual(self.wallet.balance, Decimal('1009.00'))
        self.assertEqual(
            WalletTransaction.objects.filter(
                user=self.user,
                transaction_type=WalletTransaction.TYPE_BET_PAYOUT,
            ).count(),
            1,
        )

    @override_settings(MAX_BET=Decimal('5.00'))
    def test_place_bet_rejects_stake_over_max_bet(self):
        with self.assertRaises(ValidationError):
            place_bet(
                self.user,
                self.round,
                {
                    'bet_type': Bet.TYPE_COLOR,
                    'color': GameRound.COLOR_GREEN,
                    'number': None,
                    'stake': Decimal('10.00'),
                },
            )

        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.balance, Decimal('1000.00'))
        self.assertTrue(RiskEvent.objects.filter(code='max_bet_exceeded').exists())

    def test_failed_withdraw_refunds_wallet_once(self):
        withdraw = create_withdraw_request(self.user, Decimal('100.00'))
        mark_withdraw_failed(withdraw)
        mark_withdraw_failed(withdraw)

        self.wallet.refresh_from_db()
        withdraw.refresh_from_db()
        self.assertEqual(withdraw.status, Withdraw.STATUS_FAILED)
        self.assertEqual(self.wallet.balance, Decimal('1000.00'))
        self.assertEqual(
            WalletTransaction.objects.filter(
                user=self.user,
                transaction_type=WalletTransaction.TYPE_WITHDRAW_REFUND,
            ).count(),
            1,
        )
