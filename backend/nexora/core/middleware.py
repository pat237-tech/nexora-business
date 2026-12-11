from .context import clear_context


class TenantContextResetMiddleware:
    """Efface le contexte applicatif avant et après chaque requête.

    Le contexte base de données, lui, disparaît avec la transaction de la requête.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        clear_context()
        try:
            return self.get_response(request)
        finally:
            clear_context()
