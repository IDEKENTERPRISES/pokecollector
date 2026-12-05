import logging
import os
import unittest
from unittest.mock import patch

try:
    import httpx

    from services import telegram
    from services.debug_logging import quiet_http_client_loggers

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False

TOKEN = "123456:SECRET-bot-token"


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.messages = []

    def emit(self, record):
        self.messages.append(self.format(record))


@unittest.skipUnless(DEPS_AVAILABLE, "httpx is not installed")
class TelegramTokenLoggingTests(unittest.TestCase):
    def setUp(self):
        quiet_http_client_loggers()
        root = logging.getLogger()
        self.capture = _Capture()
        self.addCleanup(root.setLevel, root.level)
        self.addCleanup(root.removeHandler, self.capture)
        # The most talkative case: debug logging lowers the root logger to DEBUG.
        root.setLevel(logging.DEBUG)
        root.addHandler(self.capture)

    def _send(self, handler):
        real_client = httpx.Client

        def client(**kwargs):
            return real_client(transport=httpx.MockTransport(handler), **kwargs)

        env = {"TELEGRAM_ENABLED": "true", "TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": "chat"}
        with patch.dict(os.environ, env), patch.object(telegram.httpx, "Client", client):
            return telegram.send_message("hello")

    def _logged(self):
        text = "\n".join(self.capture.messages)
        self.assertNotIn("SECRET", text)
        return text

    def test_successful_send_does_not_log_the_url(self):
        self.assertTrue(self._send(lambda request: httpx.Response(200)))
        self._logged()

    def test_error_status_is_logged_without_the_token(self):
        self.assertFalse(self._send(lambda request: httpx.Response(401)))
        self.assertIn("HTTP 401", self._logged())

    def test_transport_error_text_is_not_logged(self):
        def fail(request):
            raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

        self.assertFalse(self._send(fail))
        self.assertIn("ConnectError", self._logged())


if __name__ == "__main__":
    unittest.main()
