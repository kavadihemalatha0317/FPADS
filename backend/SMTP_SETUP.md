# FPADS registration email setup

Registration now sends a six-digit verification code to the email already stored for that faculty ID in the `FACULTY` table. The code expires after 10 minutes. After verification, the faculty member creates their own password. Existing accounts continue to log in as before.

To enable email sending, add the following settings to `backend/.env` (replace the example values with details from your school's mail administrator/provider):

```text
FPADS_SMTP_HOST=your-smtp-host
FPADS_SMTP_PORT=587
FPADS_SMTP_USER=your-sender-account
FPADS_SMTP_PASSWORD=provider-authorized-mail-password
FPADS_SMTP_FROM=your-verified-sender-address
```

Port 587 uses STARTTLS. Port 465 uses SSL. Do not use or share a normal personal email password; use an authorized mail credential from the provider or school administrator. Restart Flask after changing settings.

Each faculty ID must already have an approved `FACULTY` row with its registered email. The app does not create faculty records or permit arbitrary IDs. A faculty member can register once, then log in with that ID and the password they created.

`python -m unittest test_email_otp.py` runs the email helper checks with a mocked mail server; it does not send a real email.

The same mail settings are also used for **Forgot Password**. A reset code must be verified before the saved password hash is changed.

For local development only, if SMTP details are not available, set `FPADS_DEV_OTP_MODE=console` in the same PowerShell session before starting the debug Flask app. The OTP will be printed in the Flask terminal instead of being emailed. Remove this setting before deploying or sharing the app. This mode is disabled unless the debug app is running and the variable is explicitly set.
