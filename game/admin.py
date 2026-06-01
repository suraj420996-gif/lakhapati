from django.contrib import admin

from .models import Bet, GameRound, RiskEvent, RoundStats, Wallet, WalletTransaction, Withdraw


@admin.action(description='Settle selected rounds automatically')
def settle_rounds(modeladmin, request, queryset):
    for round_obj in queryset:
        round_obj.settle()


@admin.action(description='Mark selected withdrawals successful')
def mark_withdraw_success(modeladmin, request, queryset):
    for withdraw in queryset:
        withdraw.mark_success()


@admin.action(description='Mark selected withdrawals failed and refund')
def mark_withdraw_failed(modeladmin, request, queryset):
    for withdraw in queryset:
        withdraw.mark_failed()


@admin.register(Wallet)
class WalletAdmin(admin.ModelAdmin):
    list_display = ('user', 'balance', 'updated_at')
    search_fields = ('user__username', 'user__email')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(GameRound)
class GameRoundAdmin(admin.ModelAdmin):
    list_display = (
        'round_code',
        'status',
        'starts_at',
        'closes_at',
        'result_color',
        'result_number',
        'total_bets',
        'total_stake',
        'total_payout',
        'house_profit',
        'rtp_snapshot',
    )
    list_filter = ('status', 'result_color')
    search_fields = ('round_code',)
    readonly_fields = (
        'created_at',
        'status',
        'result_color',
        'result_number',
        'result_seed_hash',
        'total_stake',
        'total_payout',
        'house_profit',
        'rtp_snapshot',
    )
    exclude = ('result_seed',)
    actions = [settle_rounds]

    def total_bets(self, obj):
        return obj.bets.count()


@admin.register(Bet)
class BetAdmin(admin.ModelAdmin):
    list_display = (
        'user',
        'round',
        'bet_type',
        'color',
        'number',
        'stake',
        'odds_multiplier',
        'status',
        'payout',
        'created_at',
    )
    list_filter = ('bet_type', 'status', 'color')
    search_fields = ('user__username', 'round__round_code')
    readonly_fields = ('created_at',)


@admin.register(WalletTransaction)
class WalletTransactionAdmin(admin.ModelAdmin):
    list_display = ('user', 'transaction_type', 'amount', 'balance_after', 'round', 'bet', 'withdraw', 'created_at')
    list_filter = ('transaction_type', 'created_at')
    search_fields = ('user__username', 'user__email', 'note')
    readonly_fields = ('created_at',)


@admin.register(RoundStats)
class RoundStatsAdmin(admin.ModelAdmin):
    list_display = ('round', 'total_bets', 'total_stake', 'total_payout', 'house_profit', 'rtp', 'max_liability')
    search_fields = ('round__round_code',)
    readonly_fields = ('updated_at',)


@admin.register(RiskEvent)
class RiskEventAdmin(admin.ModelAdmin):
    list_display = ('level', 'code', 'user', 'round', 'bet', 'message', 'created_at')
    list_filter = ('level', 'code', 'created_at')
    search_fields = ('user__username', 'round__round_code', 'code', 'message')
    readonly_fields = ('created_at',)


@admin.register(Withdraw)
class WithdrawAdmin(admin.ModelAdmin):
    list_display = ('user', 'amount', 'status', 'created_at', 'processed_at')
    list_filter = ('status', 'created_at', 'processed_at')
    search_fields = ('user__username', 'user__email')
    readonly_fields = ('created_at', 'processed_at')
    actions = [mark_withdraw_success, mark_withdraw_failed]

    def save_model(self, request, obj, form, change):
        if not change:
            super().save_model(request, obj, form, change)
            return

        old_status = Withdraw.objects.get(pk=obj.pk).status
        if old_status == obj.status:
            super().save_model(request, obj, form, change)
        elif old_status == Withdraw.STATUS_PENDING and obj.status == Withdraw.STATUS_SUCCESS:
            Withdraw.objects.get(pk=obj.pk).mark_success()
        elif old_status == Withdraw.STATUS_PENDING and obj.status == Withdraw.STATUS_FAILED:
            Withdraw.objects.get(pk=obj.pk).mark_failed()
        else:
            obj.status = old_status
            super().save_model(request, obj, form, change)
