import unittest
from unittest.mock import MagicMock, patch

from backend.email_otp import (
    EmailConfigurationError,
    generate_otp,
    otp_digest,
    send_registration_otp,
)


class EmailOtpTests(unittest.TestCase):
    def test_generated_code_is_six_digits(self):
        code = generate_otp()
        self.assertEqual(len(code), 6)
        self.assertTrue(code.isdigit())

    def test_digest_is_bound_to_faculty_and_code(self):
        digest = otp_digest("test-secret", "TEST001", "faculty@example.com", "012345")
        self.assertEqual(
            digest,
            otp_digest("test-secret", "TEST001", "FACULTY@example.com", "012345"),
        )
        self.assertNotEqual(
            digest,
            otp_digest("test-secret", "OTHER001", "faculty@example.com", "012345"),
        )
        self.assertNotEqual(
            digest,
            otp_digest("test-secret", "TEST001", "faculty@example.com", "012346"),
        )

    def test_missing_mail_settings_fail_without_sending(self):
        with patch("backend.email_otp._smtp_settings", return_value={}):
            with self.assertRaises(EmailConfigurationError):
                send_registration_otp("faculty@example.com", "012345")

    def test_smtp_delivery_uses_tls_and_registered_recipient(self):
        settings = {
            "FPADS_SMTP_HOST": "mail.example.com",
            "FPADS_SMTP_PORT": "587",
            "FPADS_SMTP_USER": "sender@example.com",
            "FPADS_SMTP_PASSWORD": "test-only",
            "FPADS_SMTP_FROM": "sender@example.com",
        }
        server = MagicMock()
        with patch("backend.email_otp._smtp_settings", return_value=settings), \
             patch("backend.email_otp.smtplib.SMTP") as smtp:
            smtp.return_value.__enter__.return_value = server
            send_registration_otp("faculty@example.com", "012345")

        server.starttls.assert_called_once()
        server.login.assert_called_once_with("sender@example.com", "test-only")
        sent_message = server.send_message.call_args.args[0]
        self.assertEqual(sent_message["To"], "faculty@example.com")
        self.assertIn("012345", sent_message.get_content())


if __name__ == "__main__":
    unittest.main()