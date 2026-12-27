"""Only the durable call worker sends these messages. A send result is not a receipt."""
from datetime import timedelta
from firebase_admin import messaging


class NotificationService:
    @staticmethod
    def send(token, data, ttl):
        try:
            messaging.send(messaging.Message(token=token, data=data,
                android=messaging.AndroidConfig(priority="high", ttl=timedelta(seconds=ttl))))
            return "accepted"
        except messaging.UnregisteredError:
            return "invalid"
        except Exception:
            return "retry"
