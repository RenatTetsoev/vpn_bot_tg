# Заглушки для платежных систем
# Реальная интеграция будет позже

class CryptoBotPayment:
    def __init__(self, token):
        self.token = token
    
    async def create_invoice(self, amount_usd: float, description: str) -> dict:
        """Создание счета в Crypto Bot (тестовая версия)"""
        return {
            'invoice_id': 'test_invoice_123',
            'pay_url': 'https://example.com/pay',
            'status': 'active'
        }
    
    async def check_payment(self, invoice_id: str) -> dict:
        """Проверка статуса платежа (тестовая версия)"""
        return {
            'status': 'paid',
            'amount': '1.5'
        }

class YooKassaPayment:
    def __init__(self, shop_id, secret_key):
        self.shop_id = shop_id
        self.secret_key = secret_key
    
    async def create_payment(self, amount_rub: float, description: str) -> dict:
        """Создание платежа в ЮKassa (тестовая версия)"""
        return {
            'id': 'test_payment_123',
            'confirmation': {
                'confirmation_url': 'https://example.com/pay'
            },
            'status': 'pending'
        }
    
    async def check_payment(self, payment_id: str) -> dict:
        """Проверка статуса платежа (тестовая версия)"""
        return {
            'status': 'succeeded',
            'amount': {
                'value': '100.00',
                'currency': 'RUB'
            }
        }
