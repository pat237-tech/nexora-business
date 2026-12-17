from django.urls import path

from . import views

urlpatterns = [
    path("register", views.RegisterView.as_view(), name="register"),
    path("login", views.LoginView.as_view(), name="login"),
    path("totp/setup", views.TotpSetupView.as_view(), name="totp-setup"),
    path("totp/confirm", views.TotpConfirmView.as_view(), name="totp-confirm"),
    path("totp/verify", views.TotpVerifyView.as_view(), name="totp-verify"),
    path("totp/recovery-codes", views.TotpRecoveryCodesView.as_view(), name="totp-recovery-codes"),
    path("token/refresh", views.RefreshView.as_view(), name="token-refresh"),
    path("logout", views.LogoutView.as_view(), name="logout"),
    path("me", views.MeView.as_view(), name="me"),
    path("me/default-establishment", views.DefaultEstablishmentView.as_view(), name="default-establishment"),
    path("switch-tenant", views.SwitchTenantView.as_view(), name="switch-tenant"),
    path("password/forgot", views.PasswordForgotView.as_view(), name="password-forgot"),
    path("password/reset", views.PasswordResetView.as_view(), name="password-reset"),
]
